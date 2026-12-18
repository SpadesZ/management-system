# File Path: backend/app/core/password_policy.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.2
#
# Account passwords (root-cause fix RC-B, 2026-12-16). Until then the password rules looked only at configuration
# values (DEFAULT_ADMIN_PASSWORD), never at the credential that is actually in effect: an account created or
# seeded with a weak password, of any role, could sign in in production (M0 audit round 6). Now the one policy
# (app.core.config.password_policy_issue) is applied at every point where a password becomes effective or is used:
#   - DEFAULT_ADMIN_PASSWORD (configuration check at startup);
#   - POST /users, PATCH /users/{id}, POST /auth/register (production-like environments, every role);
#   - POST /auth/login (production-like environments, every role): a password that verifies but fails the policy
#     gets no token, HTTP 403 AUTH_PASSWORD_CHANGE_REQUIRED, and an audit record;
#   - the reset-password CLI (python -m app.cli reset-password), in every environment;
#   - startup (production-like): every ACTIVE account of every role is probed for the public example passwords.
# Round 5 (Owner decision 2026-12-18): for the ADMIN role the policy also requires at least 16 characters
# (app.core.config.role_password_issue); app.core.credential_provenance records which stored passwords meet it, so
# every request of an ADMIN in a production-like environment is checked as well.

from app.core.config import get_settings, password_policy_issue, password_policy_message

# Public example passwords shipped with this repository: .env.example, README, the login page placeholder
# (ChangeThisPassword!), the example database password (llm_finops), and the user password used by the published
# test and smoke instructions (Passw0rd!). A production-like start probes every active account for these.
PUBLIC_EXAMPLE_PASSWORDS: tuple[str, ...] = ("ChangeThisPassword!", "llm_finops", "Passw0rd!")


def account_password_context(email: str | None, name: str | None) -> tuple[str, ...]:
    """The words an attacker is assumed to know for this account (round 2, M-N1): the account's email and name and
    the configured DEFAULT_ADMIN_EMAIL and DEFAULT_ADMIN_NAME. app.core.config adds their parts (email local part split
    at . _ - +, the domain labels, every word of a name), the role names, the product names and the example values."""
    settings = get_settings()
    values = (email, name, settings.default_admin_email, settings.default_admin_name)
    return tuple(str(value) for value in values if value)


def account_password_issue(
    password: str, *, email: str | None, name: str | None, role: str | None = None
) -> str | None:
    """The policy rule that refuses this account password, or None. Used for create, update, register, the
    reset-password CLI and the production login check, always with the account's own email, name and role (the role
    reaches the one role-dependent hook, app.core.config.role_password_issue)."""
    return password_policy_issue(password, account_password_context(email, name), role=role)


def account_password_message(issue: str) -> str:
    return password_policy_message(issue, "The password")
