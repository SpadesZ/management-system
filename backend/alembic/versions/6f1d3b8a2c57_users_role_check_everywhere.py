# File Path: backend/alembic/versions/6f1d3b8a2c57_users_role_check_everywhere.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.1

"""users.role: ASCII-only canonical form, and the CHECK constraint on every database (round 2, M-N5, N7-8)

Revision 5b7e2c9d4a13 adds ck_users_role_registered when it runs. A database whose schema was stamped instead of
migrated (init_db stamps a legacy schema) never ran it and had no constraint. This revision adds the constraint
wherever it is missing, after the same steps as 5b7e2c9d4a13 with one difference: only ASCII letters are
upper-cased and only ASCII whitespace is trimmed. Python's str.upper() turns "admın" (dotless i) into "ADMIN" and
"ſecurity" (long s) into "SECURITY"; here such values are not registered role codes, so the revision fails, changes
nothing and lists the user ids. The same SQL runs online and offline (alembic upgrade --sql), so both give the
same result. A database that already has the constraint is not touched.

Revision ID: 6f1d3b8a2c57
Revises: 5b7e2c9d4a13
Create Date: 2026-12-16 20:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6f1d3b8a2c57"
down_revision: Union[str, None] = "5b7e2c9d4a13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Frozen here on purpose (a migration must not change when application code changes later).
REGISTERED_ROLE_CODES = ("ADMIN", "AUDITOR", "EMPLOYEE", "FINANCE", "MANAGER", "SECURITY")
CHECK_NAME = "ck_users_role_registered"
# ASCII whitespace only, and ASCII letters only: translate() does not depend on the database locale (upper() would
# turn "i" into a dotted capital I under a Turkish locale).
ASCII_SPACE_SQL = "' ' || chr(9) || chr(10) || chr(11) || chr(12) || chr(13)"
CANONICAL_ROLE_SQL = (
    f"translate(btrim(role, {ASCII_SPACE_SQL}), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ')"
)
ROLE_LIST_SQL = "(" + ", ".join(f"'{code}'" for code in REGISTERED_ROLE_CODES) + ")"


def canonical_role(value):
    """Python twin of CANONICAL_ROLE_SQL (used by tests): the registered role code for value, or None."""
    text = str(value if value is not None else "").strip(" \t\n\x0b\x0c\r")
    if not text.isascii():
        return None
    normalized = text.upper()
    return normalized if normalized in REGISTERED_ROLE_CODES else None


def upgrade_sql() -> str:
    return f"""
DO $$
DECLARE bad text;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = '{CHECK_NAME}' AND conrelid = 'users'::regclass
    ) THEN
        SELECT string_agg(id::text, ', ' ORDER BY id) INTO bad FROM users WHERE {CANONICAL_ROLE_SQL} NOT IN {ROLE_LIST_SQL};
        IF bad IS NOT NULL THEN
            RAISE EXCEPTION 'Refusing to migrate: users.role must be one of {", ".join(REGISTERED_ROLE_CODES)} '
                '(ASCII letters; case and surrounding ASCII spaces are ignored). These user ids have another value: %. '
                'Nothing was changed. Set a registered role for each of them and run the migration again; no role is '
                'guessed, because a guess could give or remove privileges.', bad;
        END IF;
        INSERT INTO audit_logs (actor_user_id, action, resource_type, resource_id, source, ip_address, before_json,
                                after_json, metadata_json)
        SELECT NULL, 'USER_ROLE_NORMALIZED', 'users', id::text, 'MIGRATION', NULL, jsonb_build_object('role', role),
               jsonb_build_object('role', {CANONICAL_ROLE_SQL}), jsonb_build_object('revision', '{revision}')
        FROM users WHERE role <> {CANONICAL_ROLE_SQL};
        UPDATE users SET role = {CANONICAL_ROLE_SQL} WHERE role <> {CANONICAL_ROLE_SQL};
        ALTER TABLE users ADD CONSTRAINT {CHECK_NAME} CHECK (role IN {ROLE_LIST_SQL});
    END IF;
END $$
"""


def upgrade() -> None:
    op.execute(upgrade_sql())


def downgrade() -> None:
    # The constraint belongs to 5b7e2c9d4a13 on a migrated database; it stays.
    pass
