# File Path: backend/app/db/seed.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.4

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.audit import write_audit_log
from app.core.config import Settings, get_settings
from app.core.credential_provenance import CREDENTIAL_NOT_SET_IN_PRODUCTION, mark_credentials_set, set_in_production
from app.core.password_policy import PUBLIC_EXAMPLE_PASSWORDS
from app.core.rbac import (
    REGISTERED_ROLE_CODES,
    ROLE_DEFAULT_GRANTS,
    ROLE_PERMISSION_CODE_MAP,
    ROLE_PERMISSION_NAME_MAP,
    default_permission_codes_for_role,
    normalize_role_code,
    role_code_of,
)
from app.core.security import security_manager
from app.models.entities import (
    USERS_ROLE_CHECK_NAME,
    USERS_ROLE_CHECK_SQL,
    Department,
    Permission,
    Provider,
    Role,
    RolePermission,
    User,
)
from app.models.enums import ResourceStatus, RoleCode

logger = logging.getLogger(__name__)


class AccountSafetyError(RuntimeError):
    """The accounts in the database make a start unsafe; the API and the worker print the message and exit 1."""


class PublicExamplePasswordError(AccountSafetyError):
    """Raised in a production-like environment when an active account, of any role, still uses a public example
    password (root-cause fix RC-B; MS-D52 covered ADMIN accounts only)."""

    def __init__(self, app_env: str, accounts: list[tuple[str, str]]) -> None:
        self.app_env = app_env
        self.emails = [email for email, _ in accounts]
        lines = "\n".join(f"  - {email} ({role or 'unregistered role'})" for email, role in accounts)
        super().__init__(
            f"Refusing to start with APP_ENV={app_env!r}: these active accounts in the database still use the "
            f"public example password (one of the example passwords published with this project, such as "
            f"DEFAULT_ADMIN_PASSWORD in .env.example). Set a new password for each one with "
            f"'python -m app.cli reset-password --email <email>', or deactivate it:\n{lines}"
        )


# Kept for code that imported the earlier name (MS-D52).
PublicAdminPasswordError = PublicExamplePasswordError


class UnregisteredAccountRoleError(AccountSafetyError):
    """users.role holds a value that is not a registered role code (only possible on a database whose schema was
    stamped instead of migrated, so the CHECK constraint of migration 5b7e2c9d4a13 is missing)."""

    def __init__(self, user_ids: list[int]) -> None:
        self.user_ids = user_ids
        super().__init__(
            "Refusing to start: users.role must be one of " + ", ".join(sorted(REGISTERED_ROLE_CODES)) + "; these "
            "user ids have another value: " + ", ".join(str(user_id) for user_id in user_ids) + ". Set a registered "
            "role for each of them; no role is guessed, because a guess could give or remove privileges."
        )


class RolePermissionDriftError(AccountSafetyError):
    """role_permissions differs from the canonical grants of app.core.rbac (round 2, M-N4): a production-like start
    refuses to run (fail closed) instead of repairing it silently, because the difference may be someone's attempt to
    grant a role more rights."""

    def __init__(self, app_env: str, extra: list[tuple[str, str]], missing: list[tuple[str, str]]) -> None:
        self.extra = extra
        self.missing = missing
        lines = [f"  - not allowed: {role} -> {permission}" for role, permission in extra]
        lines += [f"  - missing: {role} -> {permission}" for role, permission in missing]
        super().__init__(
            f"Refusing to start with APP_ENV={app_env!r}: the table role_permissions must grant exactly the canonical "
            "permissions of each role (app/core/rbac.py ROLE_DEFAULT_GRANTS). Remove the rows that are not allowed "
            "(and restore missing ones) and start again; requests never use a grant outside the canonical map:\n"
            + "\n".join(lines)
        )


def _stored_grants(db: Session) -> set[tuple[str, str]]:
    rows = db.execute(
        select(Role.code, Permission.code)
        .select_from(RolePermission)
        .join(Role, Role.id == RolePermission.role_id)
        .join(Permission, Permission.id == RolePermission.permission_id)
    ).all()
    return {(str(role), str(permission)) for role, permission in rows}


def _canonical_grants() -> set[tuple[str, str]]:
    return {(role, permission) for role, permissions in ROLE_DEFAULT_GRANTS.items() for permission in permissions}


def verify_role_permissions(db: Session, settings: Settings) -> None:
    """Production-like start: role_permissions must equal the canonical map (round 2, M-N4). Before, an extra row
    such as EMPLOYEE -> role.admin made every registered employee an administrator and the start said nothing.
    Development only logs the difference."""
    stored = _stored_grants(db)
    canonical = _canonical_grants()
    extra = sorted(stored - canonical)
    missing = sorted(canonical - stored)
    if not extra and not missing:
        return
    if settings.is_production_like:
        for role, permission in extra:
            write_audit_log(
                db,
                actor_user_id=None,
                action="STARTUP_REFUSED_ROLE_PERMISSION_DRIFT",
                resource_type="role_permissions",
                resource_id=f"{role}:{permission}",
                source="STARTUP",
                ip_address=None,
                before_json=None,
                after_json=None,
                metadata_json={"role": role, "permission": permission, "kind": "not_allowed"},
            )
        db.commit()
        raise RolePermissionDriftError(settings.app_env, extra, missing)
    logger.warning("role_permissions differs from the canonical grants: extra=%s missing=%s", extra, missing)


def _ensure_role_check_constraint(db: Session) -> None:
    """A stamped database (init_db stamps a legacy schema) never ran the migrations that add ck_users_role_registered;
    add it here once every role is canonical, so a stamped database is protected like a migrated one (round 2)."""
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return
    present = db.scalar(
        text(
            "SELECT 1 FROM pg_constraint WHERE conname = :name AND conrelid = to_regclass('users')"
        ),
        {"name": USERS_ROLE_CHECK_NAME},
    )
    if present is None:
        db.execute(text(f"ALTER TABLE users ADD CONSTRAINT {USERS_ROLE_CHECK_NAME} CHECK ({USERS_ROLE_CHECK_SQL})"))
        write_audit_log(
            db,
            actor_user_id=None,
            action="USER_ROLE_CHECK_ADDED",
            resource_type="users",
            resource_id=USERS_ROLE_CHECK_NAME,
            source="STARTUP",
            ip_address=None,
            before_json=None,
            after_json=None,
        )


# The credential_version trigger of migration 7a4c9e2d1b68, repeated here (a migration must not import application
# code, and application code must not import a migration). tests/unit/test_startup_round3.py checks that both are the
# same SQL.
CREDENTIAL_VERSION_FUNCTION = "users_bump_credential_version"
CREDENTIAL_VERSION_TRIGGER = "trg_users_credential_version"
CREDENTIAL_VERSION_FUNCTION_SQL = f"""
CREATE OR REPLACE FUNCTION {CREDENTIAL_VERSION_FUNCTION}() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.password_hash IS DISTINCT FROM OLD.password_hash
       OR NEW.role IS DISTINCT FROM OLD.role
       OR NEW.status IS DISTINCT FROM OLD.status THEN
        NEW.credential_version := GREATEST(COALESCE(NEW.credential_version, 0), OLD.credential_version + 1);
    ELSE
        NEW.credential_version := GREATEST(COALESCE(NEW.credential_version, 0), OLD.credential_version);
    END IF;
    RETURN NEW;
END $$
"""
CREDENTIAL_VERSION_TRIGGER_SQL = (
    f"CREATE TRIGGER {CREDENTIAL_VERSION_TRIGGER} BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION "
    f"{CREDENTIAL_VERSION_FUNCTION}()"
)


def _ensure_credential_version_trigger(db: Session) -> None:
    """Every database gets the credential_version trigger (round 3, P8-5). A stamped database, or one where the
    trigger was dropped, kept the column but not the trigger: a password reset then left the version unchanged and
    earlier tokens valid. Like the role CHECK constraint, the trigger is added at startup when it is missing (every
    APP_ENV), and the addition is audited."""
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return
    has_column = db.scalar(
        text(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'users' "
            "AND column_name = 'credential_version'"
        )
    )
    if has_column is None:
        return
    present = db.scalar(
        text("SELECT 1 FROM pg_trigger WHERE tgname = :name AND tgrelid = to_regclass('users') AND NOT tgisinternal"),
        {"name": CREDENTIAL_VERSION_TRIGGER},
    )
    if present is not None:
        return
    db.execute(text(CREDENTIAL_VERSION_FUNCTION_SQL))
    db.execute(text(CREDENTIAL_VERSION_TRIGGER_SQL))
    write_audit_log(
        db,
        actor_user_id=None,
        action="USER_CREDENTIAL_VERSION_TRIGGER_ADDED",
        resource_type="users",
        resource_id=CREDENTIAL_VERSION_TRIGGER,
        source="STARTUP",
        ip_address=None,
        before_json=None,
        after_json=None,
    )
    logger.warning("The credential_version trigger was missing on users and has been added.")


def normalize_account_roles(db: Session) -> None:
    """Every stored role is a registered role code (root-cause fix RC-A). Migration 5b7e2c9d4a13 does this and adds
    a CHECK constraint; this repeats it for a database whose schema was stamped (init_db stamps a legacy schema
    without running migrations). Variants (" admin ") are rewritten and audited; unknown values stop the start.
    Round 2: the rule is ASCII-only (app.core.rbac.normalize_role_code: "admın" is not ADMIN) and the CHECK
    constraint is added when it is missing."""
    unregistered: list[int] = []
    for user in db.scalars(select(User).order_by(User.id)).all():
        stored = user.role
        canonical = normalize_role_code(stored)
        if canonical not in REGISTERED_ROLE_CODES:
            unregistered.append(user.id)
        elif canonical != stored:
            user.role = canonical
            write_audit_log(
                db,
                actor_user_id=None,
                action="USER_ROLE_NORMALIZED",
                resource_type="users",
                resource_id=str(user.id),
                source="STARTUP",
                ip_address=None,
                before_json={"role": stored},
                after_json={"role": canonical},
            )
    if unregistered:
        db.rollback()
        raise UnregisteredAccountRoleError(unregistered)
    db.flush()
    _ensure_role_check_constraint(db)
    db.commit()


def _public_example_password_of(password_hash: str | None) -> str | None:
    """The public example password this hash verifies, or None."""
    if not password_hash:
        return None
    for example in PUBLIC_EXAMPLE_PASSWORDS:
        try:
            if security_manager.verify_password(example, password_hash):
                return example
        except ValueError:  # a hash this app did not write; it cannot be an example password's bcrypt hash
            return None
    return None


def _probe_workers() -> int:
    return max(1, min(8, os.cpu_count() or 1))


def seed_admin_email(settings: Settings) -> str:
    """The seed admin's email: DEFAULT_ADMIN_EMAIL without surrounding spaces."""
    return settings.default_admin_email.strip()


def find_seed_admin(db: Session, settings: Settings) -> User | None:
    """The seed admin: the ADMIN account whose email is DEFAULT_ADMIN_EMAIL, the exact spelling first, otherwise the
    one that differs only in case (so a changed spelling does not create a second admin). Only ADMIN accounts count
    (round 2, N7-7): before, a case-insensitive match also picked an EMPLOYEE "Admin@example.com", and the start moved
    the configured admin password onto that employee."""
    configured = seed_admin_email(settings)
    candidates = [
        user
        for user in db.scalars(select(User).where(func.lower(User.email) == configured.lower()).order_by(User.id)).all()
        if role_code_of(user) == RoleCode.ADMIN.value
    ]
    exact = [user for user in candidates if user.email == configured]
    return (exact or candidates or [None])[0]


def secure_active_accounts(db: Session, settings: Settings) -> None:
    """Production-like start: no ACTIVE account of any role may keep a public example password (RC-B; MS-D52 checked
    only accounts whose role was exactly "ADMIN").

    The settings check only sees DEFAULT_ADMIN_PASSWORD; an account created by a development run keeps whatever was
    set then. The seed admin (DEFAULT_ADMIN_EMAIL) is moved to the configured password, which has already passed
    the production checks, so the configured value is the one that works. Any other active account with a public
    example password stops the start (PublicExamplePasswordError, exit code 1). Every change and every refused
    account is audited. Other weak passwords cannot be found from a hash; the login check refuses them
    (AUTH_PASSWORD_CHANGE_REQUIRED).
    """
    if not settings.is_production_like:
        return
    accounts = db.scalars(
        select(User).where(User.status == ResourceStatus.ACTIVE.value).order_by(User.id)
    ).all()
    # bcrypt releases the GIL, so the probes of many accounts run in parallel.
    with ThreadPoolExecutor(max_workers=_probe_workers()) as pool:
        found = list(pool.map(_public_example_password_of, [account.password_hash for account in accounts]))
    seed_admin = find_seed_admin(db, settings)
    still_public: list[tuple[str, str]] = []
    seed_admin_replaced = False
    for account, example in zip(accounts, found):
        if example is None:
            continue
        if seed_admin is not None and account.id == seed_admin.id:
            seed_admin_replaced = True
            account.password_hash = security_manager.hash_password(settings.default_admin_password)
            write_audit_log(
                db,
                actor_user_id=None,
                action="SEED_ADMIN_PASSWORD_REPLACED",
                resource_type="users",
                resource_id=str(account.id),
                source="STARTUP",
                ip_address=None,
                before_json=None,
                after_json=None,
                metadata_json={"reason": "public_example_password", "role": role_code_of(account)},
            )
            logger.warning(
                "The seed admin account (DEFAULT_ADMIN_EMAIL) used a public example password; "
                "it now uses DEFAULT_ADMIN_PASSWORD."
            )
            continue
        still_public.append((account.email, role_code_of(account)))
        write_audit_log(
            db,
            actor_user_id=None,
            action="STARTUP_REFUSED_PUBLIC_EXAMPLE_PASSWORD",
            resource_type="users",
            resource_id=str(account.id),
            source="STARTUP",
            ip_address=None,
            before_json=None,
            after_json=None,
            metadata_json={"reason": "public_example_password", "role": role_code_of(account)},
        )
    if seed_admin is not None and seed_admin.status == ResourceStatus.ACTIVE.value and not seed_admin_replaced:
        _settle_seed_admin_credentials(db, settings, seed_admin)
    db.commit()
    if still_public:
        raise PublicExamplePasswordError(settings.app_env, sorted(still_public))
    _report_credentials_not_set_in_production(settings, accounts)


def _settle_seed_admin_credentials(db: Session, settings: Settings, seed_admin: User) -> None:
    """Production-like start, seed admin without a public example password (round 3, O8-1, O8-3).

    - Credentials not set in production (a development run, or a row from before provenance was recorded): when the
      stored password is DEFAULT_ADMIN_PASSWORD, which the production settings check accepted and which only the
      operator knows, the credentials are recorded as set in production. Otherwise the account cannot sign in here;
      DEFAULT_ADMIN_PASSWORD is not forced onto it (an administrator may have changed it on purpose, MS-D59), the
      start says so and audits it, and the operator sets the password with the reset-password CLI.
    - Credentials set in production, but not DEFAULT_ADMIN_PASSWORD: the password was changed in production; the
      start says that DEFAULT_ADMIN_PASSWORD does not apply to this account (O8-3: before, nothing was said and the
      operator could believe the configured value worked).
    """
    try:
        configured = security_manager.verify_password(settings.default_admin_password, seed_admin.password_hash)
    except ValueError:  # a hash this application did not write
        configured = False
    if set_in_production(seed_admin):
        if not configured:
            logger.warning(
                "The seed admin account (DEFAULT_ADMIN_EMAIL) has a password that was changed in production; "
                "DEFAULT_ADMIN_PASSWORD is used only when the seed admin is created or still has a public example "
                "password, so it does not sign in to this account."
            )
        return
    if configured:
        mark_credentials_set(seed_admin, settings)
        write_audit_log(
            db,
            actor_user_id=None,
            action="SEED_ADMIN_CREDENTIALS_SET_IN_PRODUCTION",
            resource_type="users",
            resource_id=str(seed_admin.id),
            source="STARTUP",
            ip_address=None,
            before_json=None,
            after_json=None,
            metadata_json={"reason": "configured_password", "role": role_code_of(seed_admin)},
        )
        return
    write_audit_log(
        db,
        actor_user_id=None,
        action="SEED_ADMIN_PASSWORD_NOT_APPLIED",
        resource_type="users",
        resource_id=str(seed_admin.id),
        source="STARTUP",
        ip_address=None,
        before_json=None,
        after_json=None,
        metadata_json={
            "reason": CREDENTIAL_NOT_SET_IN_PRODUCTION,
            "role": role_code_of(seed_admin),
            "credential_env": seed_admin.credential_env,
        },
    )
    logger.warning(
        "The seed admin account (DEFAULT_ADMIN_EMAIL) has a password that was not set in production and is not "
        "DEFAULT_ADMIN_PASSWORD: it cannot sign in, and DEFAULT_ADMIN_PASSWORD is not applied to it. Set its "
        "password with 'python -m app.cli reset-password --email <email>' in this environment."
    )


MAX_LISTED_ACCOUNTS = 20


def _report_credentials_not_set_in_production(settings: Settings, accounts: list[User]) -> None:
    """Log the active accounts whose credentials were not set in a production-like environment: they get HTTP 403
    AUTH_PASSWORD_CHANGE_REQUIRED at login until their password is set here (round 3, O8-1)."""
    pending = [(account.email, role_code_of(account)) for account in accounts if not set_in_production(account)]
    if not pending:
        return
    listed = "\n".join(f"  - {email} ({role})" for email, role in sorted(pending)[:MAX_LISTED_ACCOUNTS])
    more = len(pending) - MAX_LISTED_ACCOUNTS
    logger.warning(
        "APP_ENV=%r: %d active account(s) have credentials that were not set in a production-like environment (set "
        "by a development run, or before this was recorded). They cannot sign in until an administrator or "
        "'python -m app.cli reset-password --email <email>' sets their password here:\n%s%s",
        settings.app_env,
        len(pending),
        listed,
        f"\n  ... and {more} more" if more > 0 else "",
    )


# Kept for code that imported the earlier name (MS-D52).
secure_admin_accounts = secure_active_accounts


def _free_admin_employee_no(db: Session) -> str:
    """ADMIN0001, or the next ADMINnnnn that no account uses (root-cause fix RC-D: a changed DEFAULT_ADMIN_EMAIL
    made the seed insert a second ADMIN0001 and the start crash with a unique violation, exit code 3)."""
    taken = set(db.scalars(select(User.employee_no).where(User.employee_no.like("ADMIN%"))).all())
    number = 1
    while f"ADMIN{number:04d}" in taken:
        number += 1
    return f"ADMIN{number:04d}"


def seed_base_data(db: Session) -> None:
    settings = get_settings()

    admin_dept = db.scalar(select(Department).where(Department.name == "Platform"))
    if admin_dept is None:
        admin_dept = Department(name="Platform", monthly_budget_usd=Decimal("100000"), status=ResourceStatus.ACTIVE.value)
        db.add(admin_dept)
        db.flush()

    normalize_account_roles(db)
    _ensure_credential_version_trigger(db)
    db.commit()

    existing_admin = find_seed_admin(db, settings)
    same_email_account = db.scalar(select(User).where(User.email == seed_admin_email(settings)))
    if existing_admin is None and same_email_account is not None:
        # The account with DEFAULT_ADMIN_EMAIL is no longer an ADMIN (an administrator changed its role): no second
        # account with that email is created and its password is not touched.
        logger.warning("The account with DEFAULT_ADMIN_EMAIL is not an ADMIN; no seed admin is created.")
    elif existing_admin is None:
        admin = User(
            employee_no=_free_admin_employee_no(db),
            name=settings.default_admin_name,
            email=seed_admin_email(settings),
            password_hash=security_manager.hash_password(settings.default_admin_password),
            department_id=admin_dept.id,
            role=RoleCode.ADMIN.value,
            status=ResourceStatus.ACTIVE.value,
        )
        db.add(admin)

    roles_by_code: dict[str, Role] = {}
    for role_code in RoleCode:
        role = db.scalar(select(Role).where(Role.code == role_code.value))
        if role is None:
            role = Role(code=role_code.value, name=role_code.value.title())
            db.add(role)
            db.flush()
        roles_by_code[role_code.value] = role

    permissions_by_code: dict[str, Permission] = {}
    for role_code, permission_code in ROLE_PERMISSION_CODE_MAP.items():
        permission = db.scalar(select(Permission).where(Permission.code == permission_code))
        if permission is None:
            permission = Permission(
                code=permission_code,
                name=ROLE_PERMISSION_NAME_MAP.get(role_code, permission_code),
            )
            db.add(permission)
            db.flush()
        permissions_by_code[permission_code] = permission

    for role_code in RoleCode:
        role = roles_by_code.get(role_code.value)
        if role is None:
            continue

        for permission_code in default_permission_codes_for_role(role_code.value):
            permission = permissions_by_code.get(permission_code)
            if permission is None:
                continue

            existing_link = db.scalar(
                select(RolePermission).where(
                    RolePermission.role_id == role.id,
                    RolePermission.permission_id == permission.id,
                )
            )
            if existing_link is None:
                db.add(RolePermission(role_id=role.id, permission_id=permission.id))

    provider_defaults = [
        ("openai", "OpenAI", "https://api.openai.com/v1"),
        ("anthropic", "Anthropic", "https://api.anthropic.com/v1"),
        ("google", "Google Gemini", "https://generativelanguage.googleapis.com"),
        ("azure_openai", "Azure OpenAI", "https://example-resource.openai.azure.com"),
    ]
    for code, name, base_url in provider_defaults:
        provider = db.scalar(select(Provider).where(Provider.code == code))
        if provider is None:
            db.add(Provider(code=code, name=name, base_url=base_url, status=ResourceStatus.ACTIVE.value))

    db.commit()
    verify_role_permissions(db, settings)
    secure_active_accounts(db, settings)
