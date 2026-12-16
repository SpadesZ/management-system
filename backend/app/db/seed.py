# File Path: backend/app/db/seed.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.3

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import write_audit_log
from app.core.config import Settings, get_settings
from app.core.password_policy import PUBLIC_EXAMPLE_PASSWORDS
from app.core.rbac import (
    REGISTERED_ROLE_CODES,
    ROLE_PERMISSION_CODE_MAP,
    ROLE_PERMISSION_NAME_MAP,
    default_permission_codes_for_role,
    normalize_role_code,
    role_code_of,
)
from app.core.security import security_manager
from app.models.entities import Department, Permission, Provider, Role, RolePermission, User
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


def normalize_account_roles(db: Session) -> None:
    """Every stored role is a registered role code (root-cause fix RC-A). Migration 5b7e2c9d4a13 does this and adds
    a CHECK constraint; this repeats it for a database whose schema was stamped (init_db stamps a legacy schema
    without running migrations). Variants (" admin ") are rewritten and audited; unknown values stop the start."""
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


def _same_email(left: str | None, right: str | None) -> bool:
    return str(left or "").strip().casefold() == str(right or "").strip().casefold()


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
    still_public: list[tuple[str, str]] = []
    for account, example in zip(accounts, found):
        if example is None:
            continue
        if _same_email(account.email, settings.default_admin_email):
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
    db.commit()
    if still_public:
        raise PublicExamplePasswordError(settings.app_env, sorted(still_public))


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

    existing_admin = db.scalar(
        select(User).where(func.lower(User.email) == settings.default_admin_email.strip().lower())
    )
    if existing_admin is None:
        admin = User(
            employee_no=_free_admin_employee_no(db),
            name=settings.default_admin_name,
            email=settings.default_admin_email,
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
    secure_active_accounts(db, settings)
