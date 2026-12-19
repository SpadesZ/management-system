# File Path: backend/app/core/credential_provenance.py
# Timestamp: 2026-12-17T22:00:00+08:00
# Version: v0.1
#
# Credential provenance (round 3 of the S1 root-cause fix, M0 audit round 8, O8-1).
#
# Root cause: a production-like start checked the configured credentials (settings) and probed accounts for the
# public example passwords, and a production login checked the password against the policy. None of these asked
# where a stored credential came from. A development run enforces no account password policy and lets anyone sign in
# as the seed admin with the published example password; everything written in that session (an ADMIN account with
# a strong password the writer chose, a new password for the seed admin) stayed valid once the same database was
# started in production. Round 2 bound tokens to APP_ENV, which ended the development tokens but not the accounts
# written with them.
#
# Fix: every account row records where its credentials were set (users.credential_env, credential_policy_version;
# migration 8c3f5a1e9d27):
#   - insert, or a change of password_hash: the normalised APP_ENV of the writing process, and PASSWORD_POLICY_VERSION
#     when that process is production-like (it enforced the policy), else NULL;
#   - a change of role in a process that is not production-like: the same, because the account's rights were then
#     set where anyone could act as an administrator. A role change in production keeps the provenance (it never makes
#     a password set elsewhere trusted).
# The values are written by SQLAlchemy mapper events (app.models.entities), so no API, CLI or seed path can forget
# them. Plain SQL leaves them unchanged; a row inserted with SQL has NULL (unknown).
# A production-like login refuses credentials that were not set in a production-like environment (HTTP 403
# AUTH_PASSWORD_CHANGE_REQUIRED, audited with reason "credential_not_set_in_production"). The way to production is to
# set the password there: an administrator (PATCH /users/{id}) or python -m app.cli reset-password in the production
# environment.

import hashlib
import hmac

from app.core.config import (
    ADMIN_ROLE_CODE,
    MIN_ADMIN_ROLE_PASSWORD_LENGTH,
    PASSWORD_POLICY_VERSION,
    PRODUCTION_ENVS,
    Settings,
    get_settings,
    is_admin_role,
    role_password_issue,
)

CREDENTIAL_NOT_SET_IN_PRODUCTION = "credential_not_set_in_production"
# Round 5 (Owner decision 2026-12-18): an ADMIN whose stored password is not known to meet the administrator rule.
ADMIN_RULE_NOT_VERIFIED = "admin_rule_not_verified"
# Version 2 (round 6, M0 audit round 10, T10-1): the characters are counted by the round-6 definition
# (app.core.password_characters). An attestation written by round 5 may belong to a password of 12 to 15 characters
# that round 5 overcounted, so version 1 values no longer match: every ADMIN signs in once more after the upgrade.
ADMIN_RULE_ATTESTATION_VERSION = 2


def _environment(settings: Settings) -> str:
    return settings.normalized_env


def mark_credentials_set(user, settings: Settings | None = None) -> None:
    """Record that this process set the account's credentials now."""
    settings = settings or get_settings()
    user.credential_env = _environment(settings)
    user.credential_policy_version = PASSWORD_POLICY_VERSION if settings.is_production_like else None


def record_credential_write(user, *, inserted: bool, password_changed: bool, role_changed: bool) -> None:
    """Called by the mapper events before a users row is inserted or updated."""
    settings = get_settings()
    if inserted or password_changed or (role_changed and not settings.is_production_like):
        mark_credentials_set(user, settings)


def set_in_production(user) -> bool:
    """True when the account's credentials were last set by a production-like process."""
    env = user.credential_env
    return isinstance(env, str) and env in PRODUCTION_ENVS


def credential_provenance_problem(user) -> str | None:
    """Why a production-like login may not use this account's stored credentials, or None."""
    return None if set_in_production(user) else CREDENTIAL_NOT_SET_IN_PRODUCTION


# ---------------------------------------------------------------------------------------------------------------
# Round 5 (Owner decision 2026-12-18): administrator passwords have at least 16 characters (app.core.config.
# role_password_issue). The rule is checked wherever the plain-text password is at hand: create, update (also a role
# change to ADMIN with a new password), register, the reset-password CLI, DEFAULT_ADMIN_PASSWORD and the production
# login. Between logins only the bcrypt hash is stored, which does not tell the length, yet every request of an ADMIN
# in a production-like environment must be refused when the password is shorter (as the round-4 provenance check does
# for credentials not set in production). So the code that has the plain text and finds that it meets the rule writes
# users.admin_rule_attestation: an HMAC-SHA256 over the current password hash, with a key derived from JWT_SECRET_KEY.
#   - It matches only the hash it was written for: a password changed by any other path, also with SQL, has none
#     (the mapper event also clears it when password_hash changes without a new one).
#   - It cannot be written without the key, so a row edited with SQL does not get one.
#   - A new JWT_SECRET_KEY ends every attestation, like every token: the next login of each ADMIN checks the password
#     again and writes a new one (the startup lists the ADMIN accounts without one).
# ---------------------------------------------------------------------------------------------------------------


def _attestation_key(settings: Settings) -> bytes:
    return hmac.new(
        settings.jwt_secret_key.encode("utf-8"), b"management-system/admin-password-rule", hashlib.sha256
    ).digest()


def admin_rule_attestation(password_hash: str, settings: Settings | None = None) -> str:
    """The attestation for this password hash (64 hex characters)."""
    settings = settings or get_settings()
    message = f"v{ADMIN_RULE_ATTESTATION_VERSION}|min{MIN_ADMIN_ROLE_PASSWORD_LENGTH}|{password_hash}".encode("utf-8")
    return hmac.new(_attestation_key(settings), message, hashlib.sha256).hexdigest()


def admin_rule_attestation_for(password: str, password_hash: str | None, settings: Settings | None = None) -> str | None:
    """The attestation for password_hash when password (its plain text) meets the administrator rule, else None."""
    if password_hash and role_password_issue(password, ADMIN_ROLE_CODE) is None:
        return admin_rule_attestation(password_hash, settings)
    return None


def record_admin_rule(user, password: str, settings: Settings | None = None) -> None:
    """Called right after user.password_hash was set from password, or after password verified against it. Writes the
    attestation when the password meets the administrator rule (for any role, so that a later promotion to ADMIN does
    not need a new password), and clears it otherwise."""
    user.admin_rule_attestation = admin_rule_attestation_for(password, user.password_hash, settings)


def admin_rule_attested(user, settings: Settings | None = None) -> bool:
    """True when the stored attestation belongs to the stored password hash."""
    value, password_hash = user.admin_rule_attestation, user.password_hash
    if not isinstance(value, str) or not password_hash:
        return False
    return hmac.compare_digest(value, admin_rule_attestation(password_hash, settings))


def admin_rule_problem(user, settings: Settings | None = None) -> str | None:
    """For an ADMIN: ADMIN_RULE_NOT_VERIFIED when its stored password is not known to meet the administrator rule.
    None for every other role."""
    if not is_admin_role(getattr(user, "role", None)):
        return None
    return None if admin_rule_attested(user, settings) else ADMIN_RULE_NOT_VERIFIED
