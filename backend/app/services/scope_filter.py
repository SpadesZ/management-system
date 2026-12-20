# File Path: backend/app/services/scope_filter.py
# Timestamp: 2026-12-20T12:00:00+08:00
# Version: v0.3

from dataclasses import dataclass

from sqlalchemy import ColumnElement, Select, exists, or_, select, text
from sqlalchemy.orm import Session

from app.core.rbac import role_code_of
from app.models.entities import ApprovalRequest, ApprovalStep, Department, User
from app.models.enums import RoleCode


@dataclass
class ScopeContext:
    user_id: int
    role: str
    department_id: int


def get_scope_context(user: User) -> ScopeContext:
    return ScopeContext(user_id=user.id, role=role_code_of(user), department_id=user.department_id)


def get_descendant_department_ids(db: Session, root_department_id: int) -> list[int]:
    # UNION, not UNION ALL: a parent_id cycle written before PATCH /departments refused cycles (MS-D127), or
    # written outside the API, would make UNION ALL never stop. UNION drops rows already seen, so a cycle ends after one round
    # (MS-D127, M1 slice 1). For a tree the result is the same.
    sql = text(
        """
        WITH RECURSIVE department_tree AS (
            SELECT id, parent_id FROM departments WHERE id = :root_id
            UNION
            SELECT d.id, d.parent_id
            FROM departments d
            JOIN department_tree dt ON d.parent_id = dt.id
        )
        SELECT id FROM department_tree
        """
    )
    rows = db.execute(sql, {"root_id": root_department_id}).fetchall()
    return [int(row[0]) for row in rows]


def allowed_department_ids(db: Session, context: ScopeContext) -> list[int] | None:
    role = context.role
    if role in {RoleCode.ADMIN.value, RoleCode.FINANCE.value, RoleCode.SECURITY.value}:
        return None
    if role == RoleCode.MANAGER.value:
        return get_descendant_department_ids(db, context.department_id)
    return [context.department_id]


def apply_department_scope(query: Select, department_column, allowed_ids: list[int] | None) -> Select:
    if allowed_ids is None:
        return query
    if not allowed_ids:
        return query.where(text("1=0"))
    return query.where(department_column.in_(allowed_ids))


def ensure_resource_scope(resource_department_id: int | None, allowed_ids: list[int] | None) -> bool:
    if allowed_ids is None:
        return True
    if resource_department_id is None:
        return False
    return resource_department_id in allowed_ids


# One answer for "does not exist" and "exists but outside your scope", so a caller cannot probe request ids.
APPROVAL_OUT_OF_SCOPE_DETAIL = "Request not found or outside your approval scope"


class ApprovalOutOfScope(Exception):
    """The approval request does not exist or is outside the caller's approval scope.

    ``admin`` is True only for ADMIN (who sees every request), where "not found" says nothing new.
    Callers map this to one 403 (404 for ADMIN) without any content of the request.
    """

    def __init__(self, admin: bool) -> None:
        super().__init__(APPROVAL_OUT_OF_SCOPE_DETAIL)
        self.admin = admin


def approval_scope_condition(db: Session, actor: User) -> ColumnElement[bool] | None:
    """Which approval requests the caller may read or decide. None means every request (ADMIN only).

    The single approval scope rule (MS-BE-011, F M-1 regression; MS-D40, MS-D128). Every place that reads an
    approval request by id or lists them (GET/approve/reject/return under /approval-requests, Ask FinOps
    approval context, assistant conversation links) must go through this rule.
    - every caller sees the requests they submitted themselves;
    - ADMIN: every request;
    - MANAGER: requests whose requester is in the manager's department or one of its sub-departments,
      read from the requester's current department. A step assigned to a manager outside that subtree
      does not widen the scope: such a request can only be decided by ADMIN (stricter reading, see
      docs/M1_Plan.md);
    - FINANCE: requests that have a step assigned to them, and nothing else;
    - every other role: only their own requests.
    """
    role = role_code_of(actor)
    if role == RoleCode.ADMIN.value:
        return None
    own = ApprovalRequest.requester_id == actor.id
    if role == RoleCode.MANAGER.value:
        department_ids = get_descendant_department_ids(db, actor.department_id) if actor.department_id else []
        if not department_ids:
            return own
        requesters = select(User.id).where(User.department_id.in_(department_ids))
        return or_(own, ApprovalRequest.requester_id.in_(requesters))
    if role == RoleCode.FINANCE.value:
        assigned = exists().where(
            ApprovalStep.request_id == ApprovalRequest.id,
            ApprovalStep.approver_user_id == actor.id,
        )
        return or_(own, assigned)
    return own


def load_approval_in_scope(db: Session, request_id: int, actor: User) -> ApprovalRequest:
    """The request, if the caller may see it; otherwise ApprovalOutOfScope (same for missing and out of scope)."""
    condition = approval_scope_condition(db, actor)
    stmt = select(ApprovalRequest).where(ApprovalRequest.id == request_id)
    if condition is not None:
        stmt = stmt.where(condition)
    request = db.scalar(stmt)
    if request is None:
        raise ApprovalOutOfScope(admin=condition is None)
    return request


def department_would_form_cycle(db: Session, department_id: int, new_parent_id: int) -> bool:
    """True when setting department_id's parent to new_parent_id makes a cycle (MS-D127 write side).

    Takes a transaction-level advisory lock first, so two concurrent re-parentings (A under B, B under A) cannot
    each pass the check and form a cycle together. The lock is released at commit or rollback.
    """
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('ms.departments.tree'))"))
    if int(new_parent_id) == int(department_id):
        return True
    return int(new_parent_id) in set(get_descendant_department_ids(db, department_id))


def department_exists(db: Session, department_id: int) -> bool:
    # Read under the tenant's RLS: a department of another tenant is "missing" here, never a 500 (M-1).
    return db.scalar(select(Department.id).where(Department.id == department_id)) is not None


def user_exists(db: Session, user_id: int) -> bool:
    return db.scalar(select(User.id).where(User.id == user_id)) is not None
