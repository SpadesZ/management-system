# File Path: backend/alembic/versions/5b7e2c9d4a13_users_role_registered.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.1

"""users.role: canonical registered role codes only (root-cause fix RC-A)

Before this revision users.role was free text. The startup password check compared it with "ADMIN" exactly
while the permission check trimmed and upper-cased it, so an account stored as "admin" or " ADMIN" had admin
rights and was never checked (M0 audit round 6). This revision:

1. trims and upper-cases every users.role value (the same rule as app.core.rbac.canonical_role_code);
2. fails, changing nothing, when a value is still not a registered role code afterwards, and lists the user ids,
   because guessing a role for such an account could silently give or take away privileges;
3. writes one audit_logs row (USER_ROLE_NORMALIZED, source MIGRATION) for every changed row;
4. adds CHECK constraint ck_users_role_registered, so only registered role codes can be stored from now on.

The role list is frozen here on purpose (a migration must not change when application code changes later).

Revision ID: 5b7e2c9d4a13
Revises: d8f1a37c4b2e
Create Date: 2026-12-16 12:00:00.000000

"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5b7e2c9d4a13"
down_revision: Union[str, None] = "d8f1a37c4b2e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REGISTERED_ROLE_CODES = ("ADMIN", "AUDITOR", "EMPLOYEE", "FINANCE", "MANAGER", "SECURITY")
CHECK_NAME = "ck_users_role_registered"


class UnregisteredRoleValuesError(RuntimeError):
    """users.role holds values that are not registered role codes, also after trimming and upper-casing."""


def canonical_role(value):
    """The registered role code for value, or None. Frozen copy of app.core.rbac.canonical_role_code."""
    normalized = str(value or "").strip().upper()
    return normalized if normalized in REGISTERED_ROLE_CODES else None


def plan_role_changes(rows):
    """rows: (user id, stored role). Returns (changes, unregistered): changes is a list of (id, old, new) for rows
    whose stored value is not already canonical; unregistered is a sorted list of ids with no registered role."""
    changes = []
    unregistered = []
    for user_id, role in rows:
        canonical = canonical_role(role)
        if canonical is None:
            unregistered.append(user_id)
        elif canonical != role:
            changes.append((user_id, role, canonical))
    return changes, sorted(unregistered)


def _role_list_sql() -> str:
    return "(" + ", ".join(f"'{code}'" for code in REGISTERED_ROLE_CODES) + ")"


def _offline_upgrade_sql() -> None:
    """alembic upgrade --sql: the same steps as SQL (whitespace is trimmed with a regular expression; a value that
    PostgreSQL does not trim the way Python does is not registered afterwards, so the script fails closed)."""
    canonical = "upper(regexp_replace(role, '^\\s+|\\s+$', '', 'g'))"
    op.execute(
        f"""
        DO $$
        DECLARE bad text;
        BEGIN
            SELECT string_agg(id::text, ', ' ORDER BY id) INTO bad FROM users WHERE {canonical} NOT IN {_role_list_sql()};
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'users.role must be a registered role code; these user ids have another value: %. '
                    'Nothing was changed; set a registered role for each of them and run the migration again.', bad;
            END IF;
        END $$
        """
    )
    op.execute(
        f"""
        INSERT INTO audit_logs (actor_user_id, action, resource_type, resource_id, source, ip_address, before_json,
                                after_json, metadata_json)
        SELECT NULL, 'USER_ROLE_NORMALIZED', 'users', id::text, 'MIGRATION', NULL, jsonb_build_object('role', role),
               jsonb_build_object('role', {canonical}), jsonb_build_object('revision', '{revision}')
        FROM users WHERE role <> {canonical}
        """
    )
    op.execute(f"UPDATE users SET role = {canonical} WHERE role <> {canonical}")


def upgrade() -> None:
    if op.get_context().as_sql:
        _offline_upgrade_sql()
        op.create_check_constraint(CHECK_NAME, "users", "role IN " + _role_list_sql())
        return
    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, role FROM users ORDER BY id")).fetchall()
    changes, unregistered = plan_role_changes([(row[0], row[1]) for row in rows])
    if unregistered:
        raise UnregisteredRoleValuesError(
            "users.role must be one of " + ", ".join(REGISTERED_ROLE_CODES) + " (case and surrounding spaces are "
            "ignored). These user ids have another value: " + ", ".join(str(user_id) for user_id in unregistered)
            + ". Nothing was changed. Set a registered role for each of them (or delete the account) and run the "
            "migration again; the migration does not guess a role, because a guess could give or remove privileges."
        )
    for user_id, old, new in changes:
        connection.execute(sa.text("UPDATE users SET role = :new WHERE id = :id"), {"new": new, "id": user_id})
        connection.execute(
            sa.text(
                "INSERT INTO audit_logs (actor_user_id, action, resource_type, resource_id, source, ip_address, "
                "before_json, after_json, metadata_json) VALUES (NULL, 'USER_ROLE_NORMALIZED', 'users', :rid, "
                "'MIGRATION', NULL, CAST(:before AS JSONB), CAST(:after AS JSONB), CAST(:meta AS JSONB))"
            ),
            {
                "rid": str(user_id),
                "before": json.dumps({"role": old}),
                "after": json.dumps({"role": new}),
                "meta": json.dumps({"revision": revision}),
            },
        )
    op.create_check_constraint(CHECK_NAME, "users", "role IN " + _role_list_sql())


def downgrade() -> None:
    # The normalised values stay normalised: restoring " admin " would bring the defect back.
    op.drop_constraint(CHECK_NAME, "users", type_="check")
