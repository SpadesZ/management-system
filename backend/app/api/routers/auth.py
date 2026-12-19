# File Path: backend/app/api/routers/auth.py
# Timestamp: 2026-12-19T23:00:00+08:00
# Version: v0.4

import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update

from app.api.deps import CurrentUserDep, DBSessionDep, enforce_account_password_policy
from app.core.audit import write_audit_log
from app.core.config import get_settings
from app.core.credential_provenance import (
    admin_rule_attestation_for,
    admin_rule_attested,
    credential_provenance_problem,
    record_admin_rule,
)
from app.core.errors import AUTH_INVALID_CREDENTIALS, AUTH_PASSWORD_CHANGE_REQUIRED
from app.core.password_policy import account_password_issue
from app.core.rbac import role_code_of
from app.core.security import security_manager
from app.models.entities import Department, User
from app.models.enums import RoleCode
from app.schemas.auth import (
    LoginRequest,
    MeResponse,
    RegisterDepartmentOption,
    RegisterOptionsResponse,
    RegisterRequest,
    RegisterResponse,
    TokenResponse,
)

router = APIRouter(tags=["auth"])
logger = logging.getLogger(__name__)


def _generate_employee_no(seed: str) -> str:
    raw = "".join(ch for ch in str(seed or "").upper() if ch.isalnum())
    prefix = raw[:10] if raw else "USER"
    return f"REG{prefix}{uuid4().hex[:6].upper()}"[:64]


@router.post("/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: DBSessionDep) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == payload.email, User.status == "ACTIVE"))
    if user is None:
        raise _invalid_credentials()
    # Round 7 (M0 audit round 11, U11-3): a stored hash this application cannot verify (not bcrypt, or malformed,
    # e.g. written by SQL) is refused like a wrong password: 401, no token, audited, no traceback (before: HTTP 500).
    hash_problem = security_manager.stored_password_hash_problem(user.password_hash)
    verified = False
    if hash_problem is None:
        try:
            verified = security_manager.verify_password(payload.password, user.password_hash)
        except (TypeError, ValueError):
            hash_problem = STORED_HASH_VERIFY_FAILED
    if hash_problem is not None:
        _refuse_unusable_stored_hash(db, user, hash_problem)
    if not verified:
        raise _invalid_credentials()
    # Round 6 (M0 audit round 10, S10-1): the token and the attestation belong to the credentials that were verified,
    # read together in the one SELECT above. A password reset that commits while this login runs must not lend its
    # credential_version to a token issued for the old password (round 5 read the version again after its commit).
    verified_hash = user.password_hash
    verified_version = user.credential_version
    verified_claims = {"role": role_code_of(user), "department_id": user.department_id}

    if get_settings().is_production_like:
        # The credential actually in effect is checked, not only configuration (root-cause fix RC-B): in a
        # production-like environment a password that verifies but fails the password policy (public example,
        # common word, too easy to guess, ...) gets no token, for every role, also for an account that was
        # deactivated and reactivated. The refusal is audited; an administrator or the reset-password CLI sets a
        # new password. The check runs only after the password verified. A 403 therefore tells the caller that the
        # password was right (round 8, Info): accepted, as with any "password change required" answer, because the
        # 403 grants nothing (no token, every attempt audited) and a password that gets it is one the policy says an
        # attacker could find anyway; see docs/Known_Defects.md MS-D90.
        issue = account_password_issue(payload.password, email=user.email, name=user.name, role=user.role)
        if issue is None:
            # Round 3 (O8-1): the password must also have been set in a production-like environment. A development
            # run checks no account password and lets anyone act as the seed admin with the example password, so an
            # account (or a password) written there is not trusted here, however strong (app.core.credential_
            # provenance). The administrator or the reset-password CLI sets the password again in production.
            issue = credential_provenance_problem(user)
        if issue is not None:
            write_audit_log(
                db,
                actor_user_id=user.id,
                action="AUTH_LOGIN_PASSWORD_CHANGE_REQUIRED",
                resource_type="users",
                resource_id=str(user.id),
                source="API",
                ip_address=None,
                before_json=None,
                after_json=None,
                metadata_json={
                    "reason": issue,
                    "role": role_code_of(user),
                    "error_code": AUTH_PASSWORD_CHANGE_REQUIRED.code,
                    "credential_env": user.credential_env,
                },
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error_code": AUTH_PASSWORD_CHANGE_REQUIRED.code,
                    "message": AUTH_PASSWORD_CHANGE_REQUIRED.message,
                    "retryable": AUTH_PASSWORD_CHANGE_REQUIRED.retryable,
                },
            )
        # Round 5 (Owner decision 2026-12-18): the password verified and passed the policy for the account's role (an
        # ADMIN's has 16 characters or more, else 403 above with reason admin_min_length). Record that it meets the
        # administrator rule, so every later request of an ADMIN can be checked without the plain text
        # (app.api.deps.get_current_user). Written only when missing or for another hash.
        # Round 6 (S10-1): written only while the row still has the verified hash (the UPDATE waits for a concurrent
        # reset and then matches no row); if the password changed meanwhile, this login gets no token.
        if not admin_rule_attested(user):
            attestation = admin_rule_attestation_for(payload.password, verified_hash)
            if attestation is not None:
                written = db.execute(
                    update(User)
                    .where(User.id == user.id, User.password_hash == verified_hash)
                    .values(admin_rule_attestation=attestation)
                    .execution_options(synchronize_session=False)
                ).rowcount
                db.commit()
                if written != 1:
                    raise _invalid_credentials()

    access_token = security_manager.create_access_token(
        subject=str(user.id),
        additional_claims={
            **verified_claims,
            # Bound to this APP_ENV and to the credential_version read with the verified hash (round 2; see
            # app.core.security). A change of password, role or status since then makes the token invalid.
            **security_manager.bound_token_claims(verified_version),
        },
    )
    return TokenResponse(access_token=access_token)


STORED_HASH_VERIFY_FAILED = "verify_failed"
STORED_HASH_UNUSABLE_ACTION = "AUTH_LOGIN_STORED_HASH_UNUSABLE"


def _refuse_unusable_stored_hash(db, user: User, problem: str) -> None:
    """Audit a login refused because the stored password hash cannot be verified, log one line (no hash, no
    password, no traceback) and refuse with the same 401 as a wrong password."""
    write_audit_log(
        db,
        actor_user_id=user.id,
        action=STORED_HASH_UNUSABLE_ACTION,
        resource_type="users",
        resource_id=str(user.id),
        source="API",
        ip_address=None,
        before_json=None,
        after_json=None,
        metadata_json={"reason": problem, "role": role_code_of(user), "error_code": AUTH_INVALID_CREDENTIALS.code},
    )
    db.commit()
    logger.warning(
        "Login refused for user id %s: the stored password hash cannot be verified (%s); set the password again "
        "with the reset-password CLI.",
        user.id,
        problem,
    )
    raise _invalid_credentials()


def _invalid_credentials() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "error_code": AUTH_INVALID_CREDENTIALS.code,
            "message": AUTH_INVALID_CREDENTIALS.message,
            "retryable": AUTH_INVALID_CREDENTIALS.retryable,
        },
    )


@router.get("/auth/register/options", response_model=RegisterOptionsResponse)
def register_options(db: DBSessionDep) -> RegisterOptionsResponse:
    rows = db.scalars(select(Department).where(Department.status == "ACTIVE").order_by(Department.id.asc())).all()
    return RegisterOptionsResponse(
        departments=[RegisterDepartmentOption(id=dept.id, name=dept.name) for dept in rows]
    )


@router.post("/auth/register", response_model=RegisterResponse)
def register(payload: RegisterRequest, db: DBSessionDep) -> RegisterResponse:
    existing_email = db.scalar(select(User).where(User.email == payload.email))
    if existing_email is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    if len(payload.password.encode("utf-8")) > 72:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password is too long")
    # Production-like: the new password must pass the one password policy (RC-B).
    enforce_account_password_policy(payload.password, email=payload.email, name=payload.name, role=RoleCode.EMPLOYEE.value)

    department: Department | None
    if payload.department_id is not None:
        department = db.get(Department, payload.department_id)
        if department is None or department.status != "ACTIVE":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid department_id")
    else:
        department = db.scalar(select(Department).where(Department.status == "ACTIVE").order_by(Department.id.asc()))
        if department is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No active department available")

    employee_no = str(payload.employee_no or "").strip()
    if employee_no:
        exists_employee = db.scalar(select(User).where(User.employee_no == employee_no))
        if exists_employee is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Employee number already exists")
    else:
        for _ in range(10):
            candidate = _generate_employee_no(payload.email)
            if db.scalar(select(User).where(User.employee_no == candidate)) is None:
                employee_no = candidate
                break
        if not employee_no:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to generate employee number")

    user = User(
        employee_no=employee_no,
        name=payload.name,
        email=payload.email,
        password_hash=security_manager.hash_password(payload.password),
        department_id=department.id,
        manager_id=None,
        role=RoleCode.EMPLOYEE.value,
        status="ACTIVE",
    )
    record_admin_rule(user, payload.password)  # round 5: lets a later promotion to ADMIN keep this password
    db.add(user)
    db.flush()

    write_audit_log(
        db,
        actor_user_id=None,
        action="USER_REGISTER",
        resource_type="users",
        resource_id=str(user.id),
        source="PUBLIC_REGISTER",
        ip_address=None,
        before_json=None,
        after_json={"email": user.email, "role": user.role, "department_id": user.department_id},
    )

    db.commit()
    db.refresh(user)
    return RegisterResponse(
        id=user.id,
        employee_no=user.employee_no,
        name=user.name,
        email=user.email,
        department_id=user.department_id,
        role=user.role,
        status=user.status,
    )


@router.get("/me", response_model=MeResponse)
def get_me(current_user: CurrentUserDep) -> MeResponse:
    return MeResponse.model_validate(current_user)
