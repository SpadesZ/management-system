# File Path: backend/app/api/routers/departments.py
# Timestamp: 2026-05-25T12:00:00+08:00
# Version: v0.2
#
# M1 S1 follow-up (audit W H-1, M-1; MS-D127 write side; MS-D129, MS-D130): the department tree and budgets are
# the root of every department scope, so only department.write may change them. SAI-MS v1.2.0-rc.3 S-023B gives
# department.write to ADMIN and TENANT_OWNER; MANAGER is read-only. This code base has no TENANT_OWNER role yet,
# so ADMIN only.

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import asc, desc, func, select

from app.api.deps import CurrentUserDep, DBSessionDep, get_pagination_query, require_roles
from app.core.audit import write_audit_log
from app.models.entities import Department, User
from app.models.enums import RoleCode
from app.schemas.common import PaginationMeta, PaginationQuery
from app.schemas.department import DepartmentCreate, DepartmentRead, DepartmentUpdate
from app.services.scope_filter import (
    allowed_department_ids,
    department_exists,
    department_would_form_cycle,
    get_scope_context,
    user_exists,
)

DEPARTMENT_CYCLE_DETAIL = {
    "error_code": "DEPARTMENT_CYCLE",
    "message": "不能把部門搬到自己的子部門底下。",
    "retryable": False,
}


def _check_references(db, parent_id: int | None, manager_user_id: int | None) -> None:
    # Checked under the tenant's RLS before the write: a missing id and another tenant's id are both 400,
    # never a 500 from the composite foreign key (audit W M-1).
    if parent_id is not None and not department_exists(db, parent_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid parent_id")
    if manager_user_id is not None and not user_exists(db, manager_user_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid manager_user_id")

router = APIRouter(prefix="/departments", tags=["departments"])


@router.get("", response_model=dict)
def list_departments(
    db: DBSessionDep,
    current_user: CurrentUserDep,
    pagination: PaginationQuery = Depends(get_pagination_query),
) -> dict:
    context = get_scope_context(current_user)
    allowed_ids = allowed_department_ids(db, context)

    stmt = select(Department)
    if allowed_ids is not None:
        stmt = stmt.where(Department.id.in_(allowed_ids))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order_column = Department.created_at if pagination.sort_by == "created_at" else Department.id
    ordering = asc(order_column) if pagination.sort_order == "asc" else desc(order_column)

    rows = db.scalars(
        stmt.order_by(ordering)
        .offset((pagination.page - 1) * pagination.page_size)
        .limit(pagination.page_size)
    ).all()

    return {
        "items": [DepartmentRead.model_validate(row).model_dump() for row in rows],
        "meta": PaginationMeta(page=pagination.page, page_size=pagination.page_size, total=int(total)).model_dump(),
    }


@router.post("", response_model=DepartmentRead)
def create_department(
    payload: DepartmentCreate,
    db: DBSessionDep,
    actor: User = Depends(require_roles(RoleCode.ADMIN.value)),
) -> DepartmentRead:
    _check_references(db, payload.parent_id, payload.manager_user_id)
    entity = Department(
        parent_id=payload.parent_id,
        name=payload.name,
        cost_center_code=payload.cost_center_code,
        manager_user_id=payload.manager_user_id,
        monthly_budget_usd=payload.monthly_budget_usd,
        status=payload.status,
    )
    db.add(entity)
    db.flush()

    write_audit_log(
        db,
        actor_user_id=actor.id,
        action="DEPARTMENT_CREATE",
        resource_type="departments",
        resource_id=str(entity.id),
        source="API",
        ip_address=None,
        before_json=None,
        after_json={"name": entity.name, "parent_id": entity.parent_id},
    )

    db.commit()
    db.refresh(entity)
    return DepartmentRead.model_validate(entity)


@router.patch("/{department_id}", response_model=DepartmentRead)
def patch_department(
    department_id: int,
    payload: DepartmentUpdate,
    db: DBSessionDep,
    actor: User = Depends(require_roles(RoleCode.ADMIN.value)),
) -> DepartmentRead:
    entity = db.get(Department, department_id)
    if entity is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found")
    _check_references(db, payload.parent_id, payload.manager_user_id)
    if payload.parent_id is not None and department_would_form_cycle(db, entity.id, payload.parent_id):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=DEPARTMENT_CYCLE_DETAIL)

    if payload.parent_id is not None:
        entity.parent_id = payload.parent_id
    if payload.name is not None:
        entity.name = payload.name
    if payload.cost_center_code is not None:
        entity.cost_center_code = payload.cost_center_code
    if payload.manager_user_id is not None:
        entity.manager_user_id = payload.manager_user_id
    if payload.monthly_budget_usd is not None:
        entity.monthly_budget_usd = payload.monthly_budget_usd
    if payload.status is not None:
        entity.status = payload.status

    db.flush()

    write_audit_log(
        db,
        actor_user_id=actor.id,
        action="DEPARTMENT_UPDATE",
        resource_type="departments",
        resource_id=str(entity.id),
        source="API",
        ip_address=None,
        before_json=None,
        after_json={
            "name": entity.name,
            "parent_id": entity.parent_id,
            "monthly_budget_usd": str(entity.monthly_budget_usd),
            "status": entity.status,
        },
    )

    db.commit()
    db.refresh(entity)
    return DepartmentRead.model_validate(entity)
