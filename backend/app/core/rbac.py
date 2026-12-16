# File Path: backend/app/core/rbac.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.3

from app.models.enums import RoleCode

ROLE_PERMISSION_CODE_MAP: dict[str, str] = {
    RoleCode.ADMIN.value: "role.admin",
    RoleCode.FINANCE.value: "role.finance",
    RoleCode.MANAGER.value: "role.manager",
    RoleCode.EMPLOYEE.value: "role.employee",
    RoleCode.AUDITOR.value: "role.auditor",
    RoleCode.SECURITY.value: "role.security",
}

ROLE_PERMISSION_NAME_MAP: dict[str, str] = {
    RoleCode.ADMIN.value: "Allow ADMIN role operations",
    RoleCode.FINANCE.value: "Allow FINANCE role operations",
    RoleCode.MANAGER.value: "Allow MANAGER role operations",
    RoleCode.EMPLOYEE.value: "Allow EMPLOYEE role operations",
    RoleCode.AUDITOR.value: "Allow AUDITOR role operations",
    RoleCode.SECURITY.value: "Allow SECURITY role operations",
}

ROLE_DEFAULT_GRANTS: dict[str, set[str]] = {
    role_code: {permission_code}
    for role_code, permission_code in ROLE_PERMISSION_CODE_MAP.items()
}


# The registered role codes. users.role may only hold one of these (CHECK constraint ck_users_role_registered,
# migration 5b7e2c9d4a13), and every place that decides what a user may do reads the role through
# canonical_role_code() / role_code_of() (root-cause fix RC-A, 2026-12-16). Before that fix the startup check
# compared users.role with "ADMIN" exactly while the permission check normalised it, so an account stored as
# "admin" or " ADMIN" had admin rights and was never checked.
REGISTERED_ROLE_CODES: frozenset[str] = frozenset(role.value for role in RoleCode)


class UnregisteredRoleError(ValueError):
    """A role value that is not one of the registered role codes, also after trimming and upper-casing."""

    def __init__(self, value: object) -> None:
        self.value = value
        allowed = ", ".join(sorted(REGISTERED_ROLE_CODES))
        super().__init__(f"role must be one of: {allowed}")


# Only ASCII whitespace is trimmed and only ASCII letters are upper-cased (round 2, M-N5, N7-8): Python's
# str.strip() and str.upper() also act on other characters ("admın" with a dotless i becomes "ADMIN", "ſecurity" with a
# long s becomes "SECURITY", "\x1cADMIN" loses its control character), while PostgreSQL does not. The same rule is
# used by revision 6f1d3b8a2c57, by the migration guard in alembic/env.py and by the startup seed.
ROLE_ASCII_WHITESPACE = " \t\n\r\x0b\x0c"


def normalize_role_code(value: str | None) -> str:
    """The lexical normal form of a role value: surrounding ASCII whitespace removed, ASCII letters upper-cased. A
    value with any other character is returned unchanged (and so is never a registered role code)."""
    text = str(value or "").strip(ROLE_ASCII_WHITESPACE)
    if not text.isascii():
        return text
    return text.upper()


def canonical_role_code(value: str | None) -> str:
    """The one definition of a role (RC-A): the registered role code the value names, or UnregisteredRoleError.
    " admin ", "Admin" and "ADMIN" are all "ADMIN"; anything else is refused, never mapped to a default role."""
    normalized = normalize_role_code(value)
    if normalized not in REGISTERED_ROLE_CODES:
        raise UnregisteredRoleError(value)
    return normalized


def role_code_of(user) -> str:
    """The registered role code of a user object, or "" (no role, no rights) when the stored value is not one."""
    try:
        return canonical_role_code(getattr(user, "role", None))
    except UnregisteredRoleError:
        return ""


def permission_code_for_role(role_code: str | None) -> str | None:
    return ROLE_PERMISSION_CODE_MAP.get(normalize_role_code(role_code))


def default_permission_codes_for_role(role_code: str | None) -> set[str]:
    normalized = normalize_role_code(role_code)
    return set(ROLE_DEFAULT_GRANTS.get(normalized) or set())
