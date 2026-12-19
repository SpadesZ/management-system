# File Path: backend/app/api/deps.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.4

from types import SimpleNamespace
from typing import Annotated

from fastapi import Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.credential_provenance import admin_rule_problem, credential_provenance_problem
from app.core.errors import AUTH_UNAUTHORIZED, PASSWORD_POLICY_VIOLATION, SCOPE_FORBIDDEN
from app.core.password_policy import account_password_issue, account_password_message
from app.core.rbac import (
    canonical_role_code,
    default_permission_codes_for_role,
    permission_code_for_role,
    role_code_of,
)
from app.core.security import security_manager
from app.db.session import get_db_session
from app.models.entities import Permission, Role, RolePermission, User
from app.schemas.common import PaginationQuery

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

DBSessionDep = Annotated[Session, Depends(get_db_session)]


def get_current_user(db: DBSessionDep, token: Annotated[str, Depends(oauth2_scheme)]) -> User:
    try:
        payload = security_manager.decode_access_token(token)
        user_id = int(payload.get("sub"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error_code": AUTH_UNAUTHORIZED.code,
                "message": AUTH_UNAUTHORIZED.message,
                "retryable": AUTH_UNAUTHORIZED.retryable,
            },
        ) from exc

    user = db.get(User, user_id)
    # The token must have been issued in this APP_ENV and for the account's current credentials (round 2): a
    # development token is refused in production, and a password change, reset, role change or deactivation ends
    # every token issued before it. Tokens of earlier releases carry neither claim and are refused.
    # Round 4 (Q9-1): in a production-like environment the account's credentials must also have been set there, on
    # every request, not only at login. A token issued before the upgrade that added provenance (or by any path that
    # skips the login check) for an account whose credentials were set in development, or are unknown (NULL, also when
    # cleared with SQL), is refused; the same rule as the production login (app.core.credential_provenance).
    # Round 5 (Owner decision 2026-12-18): in a production-like environment an ADMIN must also have a stored password
    # that is known to meet the administrator rule (at least 16 characters), on every request: a token issued before
    # the rule, or for a password set by a path that did not check it, is refused (app.core.credential_provenance.
    # admin_rule_problem). The next login checks the password and records it when it meets the rule.
    production_like = get_settings().is_production_like
    if (
        user is None
        or user.status != "ACTIVE"
        or security_manager.token_binding_problem(payload, user.credential_version) is not None
        or (production_like and credential_provenance_problem(user) is not None)
        or (production_like and admin_rule_problem(user) is not None)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error_code": AUTH_UNAUTHORIZED.code,
                "message": AUTH_UNAUTHORIZED.message,
                "retryable": AUTH_UNAUTHORIZED.retryable,
            },
        )
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def _forbidden_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "error_code": SCOPE_FORBIDDEN.code,
            "message": SCOPE_FORBIDDEN.message,
            "retryable": SCOPE_FORBIDDEN.retryable,
        },
    )


def _load_role_permission_codes(db: Session, role_code: str) -> set[str]:
    """The permissions of a role: the grants stored in role_permissions, limited to the canonical grants of
    app.core.rbac (round 2, M-N4). The table can take a grant away (an operator may revoke one), but a row that is
    not in the canonical map (for example EMPLOYEE -> role.admin written with SQL) gives nothing. A production-like
    start also refuses to run while the table differs from the canonical map (app.db.seed)."""
    normalized_role = role_code_of(SimpleNamespace(role=role_code))
    if not normalized_role:  # not a registered role: no permissions
        return set()
    canonical = default_permission_codes_for_role(normalized_role)

    stmt = (
        select(Permission.code)
        .select_from(Role)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(Role.code == normalized_role)
    )
    return {str(code) for code in db.scalars(stmt).all() if code} & canonical


def require_roles(*allowed_roles: str):
    allowed_role_set = {canonical_role_code(role) for role in allowed_roles}
    required_permission_codes = {
        code
        for code in (permission_code_for_role(role_code) for role_code in allowed_role_set)
        if code is not None
    }

    def _checker(current_user: CurrentUserDep, db: DBSessionDep) -> User:
        if not required_permission_codes:
            raise _forbidden_exception()

        granted_permission_codes = _load_role_permission_codes(db, current_user.role)
        if granted_permission_codes.isdisjoint(required_permission_codes):
            raise _forbidden_exception()
        return current_user

    return _checker


def _password_policy_exception(issue: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={
            "error_code": PASSWORD_POLICY_VIOLATION.code,
            "message": account_password_message(issue),
            "reason": issue,
            "retryable": PASSWORD_POLICY_VIOLATION.retryable,
        },
    )


def enforce_admin_role_change(user: User, new_role: str | None, new_password: str | None) -> None:
    """Round 5 (Owner decision 2026-12-18): in a production-like environment an account becomes ADMIN only when its
    password is known to meet the administrator rule (at least 16 characters). With a new password in the same
    request, that password is checked for the ADMIN role (enforce_account_password_policy). Without one, the stored
    password must carry the attestation written when it was last set or verified in plain text; otherwise the role
    change is refused (HTTP 422, reason admin_rule_not_verified) and nothing is changed. Refusing is the safer choice
    than changing the role and asking for a reset afterwards: the account never holds the ADMIN role with a password
    that may be short, not even until its next request."""
    from app.core.config import is_admin_role
    from app.core.credential_provenance import ADMIN_RULE_NOT_VERIFIED, admin_rule_attested

    if new_role is None or not get_settings().is_production_like or not is_admin_role(new_role):
        return
    if is_admin_role(user.role):  # not a change to ADMIN; the per-request check covers an existing ADMIN
        return
    if new_password is not None or admin_rule_attested(user):
        return
    raise _password_policy_exception(ADMIN_RULE_NOT_VERIFIED)


def enforce_admin_credential_invariant(db: Session, user: User, *, changed: bool) -> None:
    """Round 6 (M0 audit round 10, S10-3): in a production-like environment, an update that changed an account's role
    or password does not leave it an ADMIN whose stored password is not known to meet the administrator rule
    (enforce_admin_role_change checks the request, this checks the result; app.api.routers.users.patch_user locks the
    row, so the result is what is committed). The update is rolled back and refused (HTTP 422, reason
    admin_rule_not_verified). An update that changed neither (for example deactivating such an ADMIN) is not refused."""
    from app.core.config import is_admin_role
    from app.core.credential_provenance import ADMIN_RULE_NOT_VERIFIED, admin_rule_attested

    if not changed or not get_settings().is_production_like or not is_admin_role(user.role):
        return
    if admin_rule_attested(user):
        return
    db.rollback()
    raise _password_policy_exception(ADMIN_RULE_NOT_VERIFIED)


def enforce_account_password_policy(
    password: str | None, *, email: str | None, name: str | None, role: str | None = None
) -> None:
    """In a production-like environment a password that becomes effective (create, update, register) must pass the
    password policy, for every role (root-cause fix RC-B). HTTP 422 PASSWORD_POLICY_VIOLATION names the rule, never
    the password. Development keeps accepting any password so local test fixtures keep working."""
    if password is None or not get_settings().is_production_like:
        return
    issue = account_password_issue(password, email=email, name=name, role=role)
    if issue is None:
        return
    raise _password_policy_exception(issue)


def get_pagination_query(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(default="id"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    timezone: str = Query(default="UTC"),
) -> PaginationQuery:
    return PaginationQuery(
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
        start_at=start_at,
        end_at=end_at,
        timezone=timezone,
    )
