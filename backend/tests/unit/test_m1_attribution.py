# File Path: backend/tests/unit/test_m1_attribution.py
# Timestamp: 2026-12-22T20:00:00+08:00
# Version: v0.1
# M1 S7, MS-D30 regression (SAI-MS v1.2.0-rc.3 plan section 25.4 step 1, invariant 25.1-4): a resource usage event
# recorded without a user keeps actor_user_id NULL with attribution UNKNOWN, never the recorder's id. The first test
# is the former known-defect reproduction (tests/known_defects/test_kd_unit.py at dbfdf55) with the assertion
# inverted; the live behaviour, the database constraints and the historical classification are in
# tests/test_m1_attribution_live.py.

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError


def _create(monkeypatch, payload, recorder):
    from app.api.routers import resource_usage_events as router_module

    monkeypatch.setattr(router_module, "get_scope_context", lambda _actor: None)
    monkeypatch.setattr(router_module, "allowed_department_ids", lambda _db, _context: None)
    monkeypatch.setattr(router_module, "ensure_resource_scope", lambda _department_id, _allowed: True)
    monkeypatch.setattr(router_module, "require_reference", lambda *_a, **_k: None)
    monkeypatch.setattr(router_module, "recompute_limit_state", lambda *_a, **_k: None)
    audits: list[dict] = []
    monkeypatch.setattr(router_module, "write_audit_log", lambda _db, **kwargs: audits.append(kwargs))
    monkeypatch.setattr(router_module, "ResourceUsageEventRead", SimpleNamespace(model_validate=lambda event: event))
    db = MagicMock()
    db.get.return_value = SimpleNamespace(department_id=3)  # the API key the usage belongs to
    db.scalar.return_value = None  # no duplicate external id
    event = router_module.create_resource_usage_event(payload, db, recorder)
    assert db.add.call_args.args[0] is event
    return event, audits


def test_ms_d30_regression_usage_without_a_user_stays_unattributed(monkeypatch):
    from app.schemas.resource_usage_event import ResourceUsageEventCreate

    recorder = SimpleNamespace(id=42, role="ADMIN")
    # An aggregate import: the provider reports usage for a shared key, with no individual user.
    payload = ResourceUsageEventCreate(api_key_id=5, event_source="PROVIDER_IMPORT", input_tokens=1000, output_tokens=200)
    assert payload.actor_user_id is None

    event, audits = _create(monkeypatch, payload, recorder)

    assert event.actor_user_id is None  # was recorder.id (MS-D30)
    assert event.recording_actor_id == recorder.id
    assert event.attribution_status == "UNKNOWN"
    assert audits[0]["after_json"]["actor_user_id"] is None
    assert audits[0]["after_json"]["recording_actor_id"] == recorder.id
    assert audits[0]["after_json"]["attribution_status"] == "UNKNOWN"


@pytest.mark.parametrize("role", ["ADMIN", "FINANCE"])
def test_a_user_named_by_admin_or_finance_is_reported_not_verified(monkeypatch, role):
    from app.schemas.resource_usage_event import ResourceUsageEventCreate

    recorder = SimpleNamespace(id=42, role=role)
    payload = ResourceUsageEventCreate(api_key_id=5, actor_user_id=7, input_tokens=1)
    event, _audits = _create(monkeypatch, payload, recorder)
    assert (event.actor_user_id, event.recording_actor_id, event.attribution_status) == (7, 42, "REPORTED")


def test_naming_oneself_is_still_only_reported(monkeypatch):
    from app.schemas.resource_usage_event import ResourceUsageEventCreate

    recorder = SimpleNamespace(id=42, role="ADMIN")
    payload = ResourceUsageEventCreate(api_key_id=5, actor_user_id=42, input_tokens=1)
    event, _audits = _create(monkeypatch, payload, recorder)
    assert (event.actor_user_id, event.recording_actor_id, event.attribution_status) == (42, 42, "REPORTED")


@pytest.mark.parametrize("field,value", [("attribution_status", "VERIFIED"), ("recording_actor_id", 1)])
def test_a_client_cannot_set_the_recorder_or_the_status(field, value):
    from app.schemas.resource_usage_event import ResourceUsageEventCreate

    with pytest.raises(ValidationError) as refused:
        ResourceUsageEventCreate.model_validate({"api_key_id": 5, field: value})
    assert f"{field} is set by the server" in str(refused.value)


def test_the_import_path_never_writes_verified():
    """Plan 25.4: VERIFIED is for identities the system proved (gateway, a key bound to one user, a per-user
    provider report). The manual import endpoint proves nothing about who used the resource."""
    from pathlib import Path

    from app.api.routers import resource_usage_events as router_module

    source = Path(router_module.__file__).read_text(encoding="utf-8")
    assert "VERIFIED" not in source.replace("LEGACY_UNVERIFIED", "")
    assert "actor_user_id or actor.id" not in source


def test_the_enum_has_the_four_states_of_the_spec():
    from app.models.enums import AttributionStatus

    assert [state.value for state in AttributionStatus] == ["VERIFIED", "REPORTED", "UNKNOWN", "LEGACY_UNVERIFIED"]


def test_no_report_attributes_resource_usage_events_to_a_person():
    """Plan 25.4: personal measured usage takes only VERIFIED rows; LEGACY_UNVERIFIED and UNKNOWN never enter it.
    In M1 no endpoint or service reports resource_usage_events per person: the only readers are the department-scoped
    list and the per-key / per-account limit totals. A new reader that groups or filters by actor_user_id must
    filter on attribution_status first; this test fails when one appears, so the filter is reviewed with it."""
    from pathlib import Path

    import app

    root = Path(app.__file__).resolve().parent
    readers = sorted(
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if "ResourceUsageEvent" in path.read_text(encoding="utf-8")
    )
    assert readers == [
        "api/routers/resource_usage_events.py", "models/__init__.py", "models/entities.py",
        "schemas/resource_usage_event.py", "services/resource_limits.py",
    ]
    for name in ("api/routers/resource_usage_events.py", "services/resource_limits.py"):
        source = (root / name).read_text(encoding="utf-8")
        assert "ResourceUsageEvent.actor_user_id" not in source, name
