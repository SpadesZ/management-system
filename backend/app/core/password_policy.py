# File Path: backend/app/core/password_policy.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.1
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

from app.core.config import password_policy_issue, password_policy_message

# Public example passwords shipped with this repository: .env.example, README, the login page placeholder
# (ChangeThisPassword!), the example database password (llm_finops), and the user password used by the published
# test and smoke instructions (Passw0rd!). A production-like start probes every active account for these.
PUBLIC_EXAMPLE_PASSWORDS: tuple[str, ...] = ("ChangeThisPassword!", "llm_finops", "Passw0rd!")


def account_password_issue(password: str, *, email: str | None, name: str | None) -> str | None:
    """The policy rule that refuses this account password, or None. The account's email and name count as words an
    attacker knows."""
    return password_policy_issue(password, tuple(value for value in (email, name) if value))


def account_password_message(issue: str) -> str:
    return password_policy_message(issue, "The password")
