# File Path: backend/app/api/routers/approvals.py
# Timestamp: 2026-12-20T12:00:00+08:00
# Version: v0.2
#
# M1 slice 1 (SAI-MS v1.2.0-rc.3, MS-BE-011 F M-1 regression, plan section 25.9 M1 "fix first"; MS-D40):
# every read and every decision is limited to the caller's approval scope (see _scope_condition).

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import ColumnElement, asc, desc, exists, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUserDep, DBSessionDep, get_pagination_query, require_roles
from app.core.audit import write_audit_log
from app.core.rbac import role_code_of
from app.models.entities import ApprovalRequest, ApprovalStep, User
from app.models.enums import ApprovalStatus, RoleCode
from app.schemas.approval import ApprovalDecisionRequest, ApprovalRequestCreate, ApprovalRequestRead
from app.schemas.common import PaginationMeta, PaginationQuery
from app.services.scope_filter import get_descendant_department_ids

router = APIRouter(prefix="/approval-requests", tags=["approval-requests"])

# One answer for "does not exist" and "exists but outside your scope", so a caller cannot probe request ids.
OUT_OF_SCOPE_DETAIL = "Request not found or outside your approval scope"


def _scope_condition(db: Session, actor: User) -> ColumnElement[bool] | None:
    """Which approval requests the caller may read or decide. None means every request (ADMIN only).

    MS-BE-011 (data scope "own department and its sub-departments" for MANAGER; F M-1 regression):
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


def _load_in_scope(db: Session, request_id: int, actor: User) -> ApprovalRequest:
    """The request, if the caller may see it; otherwise one 403 that says nothing about the request."""
    condition = _scope_condition(db, actor)
    stmt = select(ApprovalRequest).where(ApprovalRequest.id == request_id)
    if condition is not None:
        stmt = stmt.where(condition)
    request = db.scalar(stmt)
    if request is None:
        if condition is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=OUT_OF_SCOPE_DETAIL)
    return request


@router.get("", response_model=dict)
def list_approval_requests(
    db: DBSessionDep,
    current_user: CurrentUserDep,
    pagination: PaginationQuery = Depends(get_pagination_query),
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
) -> dict:
    stmt = select(ApprovalRequest)
    condition = _scope_condition(db, current_user)
    if condition is not None:
        stmt = stmt.where(condition)

    normalized_status = str(status_filter or "").strip().upper()
    if normalized_status:
        allowed_statuses = {
            ApprovalStatus.PENDING.value,
            ApprovalStatus.APPROVED.value,
            ApprovalStatus.REJECTED.value,
            ApprovalStatus.CANCELLED.value,
        }
        if normalized_status not in allowed_statuses:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid approval status filter")
        stmt = stmt.where(ApprovalRequest.status == normalized_status)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order_column = ApprovalRequest.submitted_at if pagination.sort_by == "submitted_at" else ApprovalRequest.id
    ordering = asc(order_column) if pagination.sort_order == "asc" else desc(order_column)

    rows = db.scalars(
        stmt.order_by(ordering)
        .offset((pagination.page - 1) * pagination.page_size)
        .limit(pagination.page_size)
    ).all()

    return {
        "items": [ApprovalRequestRead.model_validate(row).model_dump() for row in rows],
        "meta": PaginationMeta(page=pagination.page, page_size=pagination.page_size, total=int(total)).model_dump(),
    }


@router.post("", response_model=ApprovalRequestRead)
def create_approval_request(
    payload: ApprovalRequestCreate,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> ApprovalRequestRead:
    request = ApprovalRequest(
        requester_id=current_user.id,
        request_type=payload.request_type,
        target_type=payload.target_type,
        target_id=payload.target_id,
        reason=payload.reason,
        payload_json=payload.payload_json,
        status=ApprovalStatus.PENDING.value,
    )
    db.add(request)
    db.flush()

    step = ApprovalStep(
        request_id=request.id,
        step_no=1,
        approver_user_id=current_user.manager_id or current_user.id,
        approver_role=RoleCode.MANAGER.value,
        status=ApprovalStatus.PENDING.value,
    )
    db.add(step)

    write_audit_log(
        db,
        actor_user_id=current_user.id,
        action="APPROVAL_REQUEST_CREATE",
        resource_type="approval_requests",
        resource_id=str(request.id),
        source="API",
        ip_address=None,
        before_json=None,
        after_json={"request_type": request.request_type, "target_type": request.target_type},
    )

    db.commit()
    db.refresh(request)
    return ApprovalRequestRead.model_validate(request)


@router.post("/{request_id}/approve", response_model=ApprovalRequestRead)
def approve_request(
    request_id: int,
    payload: ApprovalDecisionRequest,
    db: DBSessionDep,
    actor: User = Depends(require_roles(RoleCode.ADMIN.value, RoleCode.MANAGER.value, RoleCode.FINANCE.value)),
) -> ApprovalRequestRead:
    request = _load_in_scope(db, request_id, actor)

    step = db.scalar(
        select(ApprovalStep)
        .where(ApprovalStep.request_id == request_id, ApprovalStep.status == ApprovalStatus.PENDING.value)
        .order_by(ApprovalStep.step_no)
    )
    if step is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No pending approval step")

    if step.approver_user_id != actor.id and role_code_of(actor) != RoleCode.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not approver")

    step.status = ApprovalStatus.APPROVED.value
    step.decision_reason = payload.decision_reason
    step.decided_at = datetime.now(UTC)

    request.status = ApprovalStatus.APPROVED.value
    request.resolved_at = datetime.now(UTC)

    write_audit_log(
        db,
        actor_user_id=actor.id,
        action="APPROVAL_REQUEST_APPROVE",
        resource_type="approval_requests",
        resource_id=str(request.id),
        source="API",
        ip_address=None,
        before_json={"status": ApprovalStatus.PENDING.value},
        after_json={"status": request.status, "decision_reason": payload.decision_reason},
    )

    db.commit()
    db.refresh(request)
    return ApprovalRequestRead.model_validate(request)


@router.post("/{request_id}/reject", response_model=ApprovalRequestRead)
def reject_request(
    request_id: int,
    payload: ApprovalDecisionRequest,
    db: DBSessionDep,
    actor: User = Depends(require_roles(RoleCode.ADMIN.value, RoleCode.MANAGER.value, RoleCode.FINANCE.value)),
) -> ApprovalRequestRead:
    request = _load_in_scope(db, request_id, actor)

    step = db.scalar(
        select(ApprovalStep)
        .where(ApprovalStep.request_id == request_id, ApprovalStep.status == ApprovalStatus.PENDING.value)
        .order_by(ApprovalStep.step_no)
    )
    if step is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No pending approval step")

    if step.approver_user_id != actor.id and role_code_of(actor) != RoleCode.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not approver")

    step.status = ApprovalStatus.REJECTED.value
    step.decision_reason = payload.decision_reason
    step.decided_at = datetime.now(UTC)

    request.status = ApprovalStatus.REJECTED.value
    request.resolved_at = datetime.now(UTC)

    write_audit_log(
        db,
        actor_user_id=actor.id,
        action="APPROVAL_REQUEST_REJECT",
        resource_type="approval_requests",
        resource_id=str(request.id),
        source="API",
        ip_address=None,
        before_json={"status": ApprovalStatus.PENDING.value},
        after_json={"status": request.status, "decision_reason": payload.decision_reason},
    )

    db.commit()
    db.refresh(request)
    return ApprovalRequestRead.model_validate(request)


@router.post("/{request_id}/return", response_model=ApprovalRequestRead)
def return_request(
    request_id: int,
    payload: ApprovalDecisionRequest,
    db: DBSessionDep,
    actor: User = Depends(require_roles(RoleCode.ADMIN.value, RoleCode.MANAGER.value, RoleCode.FINANCE.value)),
) -> ApprovalRequestRead:
    request = _load_in_scope(db, request_id, actor)

    step = db.scalar(
        select(ApprovalStep)
        .where(ApprovalStep.request_id == request_id, ApprovalStep.status == ApprovalStatus.PENDING.value)
        .order_by(ApprovalStep.step_no)
    )
    if step is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No pending approval step")

    if step.approver_user_id != actor.id and role_code_of(actor) != RoleCode.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not approver")

    step.status = ApprovalStatus.CANCELLED.value
    step.decision_reason = payload.decision_reason
    step.decided_at = datetime.now(UTC)

    request.status = ApprovalStatus.CANCELLED.value
    request.resolved_at = datetime.now(UTC)

    write_audit_log(
        db,
        actor_user_id=actor.id,
        action="APPROVAL_REQUEST_RETURN",
        resource_type="approval_requests",
        resource_id=str(request.id),
        source="API",
        ip_address=None,
        before_json={"status": ApprovalStatus.PENDING.value},
        after_json={"status": request.status, "decision_reason": payload.decision_reason},
    )

    db.commit()
    db.refresh(request)
    return ApprovalRequestRead.model_validate(request)
