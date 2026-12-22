# File Path: backend/tests/test_m1_project_write_live.py
# Timestamp: 2026-12-22T23:00:00+08:00
# Version: v0.1
# M1 audit Z-0 (= audit Y N-2, MS-D144): only ADMIN may create or change projects. SAI-MS v1.2.0-rc.3 S-023B gives
# project.write to ADMIN and TENANT_OWNER (FINANCE read-only, MANAGER reads its own departments); EP-C4 POST
# /projects and PATCH /projects/{id} need project.write. This code base has no TENANT_OWNER yet, so ADMIN only, as
# for departments (MS-D129). Reproduces auditor Z's probe (probe-n2-projects.txt): a MANAGER outside a project's
# department renamed it, made itself the owner, moved it into its own department (then saw it in its list), and
# created a project in another department; owner_user_id answered 400 for a missing user and 200 for an existing
# one, an oracle for user ids outside the manager's scope.
# Needs the running stack, like the other tests/test_*_live.py files.

import uuid

import pytest

from tests.test_m1_approval_scope_live import ADMIN_EMAIL, ADMIN_PASSWORD, _department, _login, _request, _user

pytestmark = pytest.mark.live

UNKNOWN_ID = 2_000_000_000
FORBIDDEN = 403


@pytest.fixture(scope="module")
def admin_headers() -> dict[str, str]:
    return _login(ADMIN_EMAIL, ADMIN_PASSWORD)


def _project(admin_headers: dict, department_id: int, owner_user_id: int, prefix: str) -> dict:
    status, body = _request(
        "POST", "/projects",
        {"code": f"{prefix}{uuid.uuid4().hex[:8]}".upper(), "name": f"{prefix} project", "department_id": department_id,
         "owner_user_id": owner_user_id},
        headers=admin_headers,
    )
    assert status == 200, body
    return body


def _listed(headers: dict) -> dict[int, dict]:
    rows: dict[int, dict] = {}
    for page in range(1, 10_000):
        status, listing = _request("GET", f"/projects?page={page}&page_size=200", headers=headers)
        assert status == 200, listing
        rows.update({int(item["id"]): item for item in listing["items"]})
        if len(listing["items"]) < 200:
            return rows
    raise AssertionError("listing did not end")


@pytest.fixture(scope="module")
def org(admin_headers):
    own = _department(admin_headers, "m1-z0-own")
    other = _department(admin_headers, "m1-z0-other")
    manager, manager_headers = _user(admin_headers, "m1_z0_mgr", "MANAGER", department_id=own)
    colleague, _ = _user(admin_headers, "m1_z0_own_emp", "EMPLOYEE", department_id=own)
    stranger, _ = _user(admin_headers, "m1_z0_other_emp", "EMPLOYEE", department_id=other)
    return {
        "own": own, "other": other, "manager": manager, "manager_headers": manager_headers,
        "colleague": colleague, "stranger": stranger,
        "other_project": _project(admin_headers, other, stranger["id"], "z0o"),
        "own_project": _project(admin_headers, own, colleague["id"], "z0w"),
    }


def test_a_manager_cannot_change_or_create_projects_anywhere(admin_headers, org):
    """The auditor's probe: rename, take over and move another department's project, create one there; and the
    same on the manager's own department (project.write is ADMIN only). Every attempt is 403 and changes nothing."""
    headers = org["manager_headers"]
    other_id, own_id = int(org["other_project"]["id"]), int(org["own_project"]["id"])
    before = _listed(admin_headers)
    assert other_id not in _listed(headers)
    for project_id in (other_id, own_id):
        for body in ({"name": f"renamed-{uuid.uuid4().hex[:6]}"}, {"owner_user_id": org["manager"]["id"]},
                     {"department_id": org["own"]}, {"department_id": org["other"]}, {"status": "ARCHIVED"}):
            status, answer = _request("PATCH", f"/projects/{project_id}", body, headers=headers)
            assert status == FORBIDDEN, (project_id, body, answer)
    for department_id in (org["other"], org["own"]):
        code = f"Z0M{uuid.uuid4().hex[:8]}".upper()
        status, answer = _request("POST", "/projects",
                                  {"code": code, "name": "by manager", "department_id": department_id,
                                   "owner_user_id": org["manager"]["id"]}, headers=headers)
        assert status == FORBIDDEN, (department_id, answer)
    after = _listed(admin_headers)
    assert after[other_id] == before[other_id] and after[own_id] == before[own_id]
    assert set(after) == set(before)  # nothing created
    assert other_id not in _listed(headers)


def test_a_manager_gets_one_answer_whatever_the_ids(admin_headers, org):
    """No existence oracle: a missing project or user, a user outside the manager's scope and one inside it give the
    same answer (the role check runs before anything is looked up)."""
    headers = org["manager_headers"]
    answers = set()
    for owner in (UNKNOWN_ID, org["stranger"]["id"], org["colleague"]["id"]):
        for department_id in (UNKNOWN_ID, org["other"], org["own"]):
            status, body = _request("POST", "/projects",
                                    {"code": f"Z0Q{uuid.uuid4().hex[:8]}".upper(), "name": "q",
                                     "department_id": department_id, "owner_user_id": owner}, headers=headers)
            answers.add((status, repr(body)))
        for project_id in (UNKNOWN_ID, int(org["other_project"]["id"]), int(org["own_project"]["id"])):
            status, body = _request("PATCH", f"/projects/{project_id}", {"owner_user_id": owner}, headers=headers)
            answers.add((status, repr(body)))
    assert len(answers) == 1, answers
    assert next(iter(answers))[0] == FORBIDDEN


def test_other_roles_cannot_write_projects_and_admin_still_can(admin_headers, org):
    target = int(org["own_project"]["id"])
    for role in ("FINANCE", "EMPLOYEE", "SECURITY", "AUDITOR"):
        _, headers = _user(admin_headers, f"m1_z0_{role.lower()}", role, department_id=org["own"])
        status, body = _request("PATCH", f"/projects/{target}", {"name": "x"}, headers=headers)
        assert status == FORBIDDEN, (role, body)
        status, body = _request("POST", "/projects", {"code": f"Z0R{uuid.uuid4().hex[:8]}".upper(), "name": "x",
                                                      "department_id": org["own"],
                                                      "owner_user_id": org["colleague"]["id"]}, headers=headers)
        assert status == FORBIDDEN, (role, body)
    name = f"renamed by admin {uuid.uuid4().hex[:6]}"
    status, body = _request("PATCH", f"/projects/{target}", {"name": name, "department_id": org["other"]},
                            headers=admin_headers)
    assert status == 200 and body["name"] == name and int(body["department_id"]) == org["other"], body
    status, body = _request("PATCH", f"/projects/{target}", {"department_id": org["own"]}, headers=admin_headers)
    assert status == 200, body
