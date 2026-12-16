# File Path: backend/alembic/versions/7a4c9e2d1b68_users_credential_version.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.1

"""users.credential_version: access tokens are bound to the account's credential state (round 2, M-N3, N7-5)

Before this revision an access token named only the user id and its expiry: it stayed valid after the password was
changed or reset, after a role change and across an upgrade (M0 audit round 7). Every access token now carries the
account's credential_version (claim "cv"), and a request is refused when it differs from the stored value.

The version is raised by the database itself, in a BEFORE UPDATE trigger, whenever password_hash, role or status
changes, whatever writes the row (API, CLI, startup seed, migration or plain SQL), so no write path can forget it.
It never decreases: an UPDATE may raise it (to log an account out everywhere) but not lower it.

Revision ID: 7a4c9e2d1b68
Revises: 6f1d3b8a2c57
Create Date: 2026-12-16 20:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7a4c9e2d1b68"
down_revision: Union[str, None] = "6f1d3b8a2c57"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FUNCTION_NAME = "users_bump_credential_version"
TRIGGER_NAME = "trg_users_credential_version"


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("credential_version", sa.Integer(), nullable=False, server_default=sa.text("1"))
    )
    op.execute(
        f"""
CREATE OR REPLACE FUNCTION {FUNCTION_NAME}() RETURNS trigger LANGUAGE plpgsql AS $$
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
    )
    op.execute(
        f"CREATE TRIGGER {TRIGGER_NAME} BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION {FUNCTION_NAME}()"
    )


def downgrade() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS {TRIGGER_NAME} ON users")
    op.execute(f"DROP FUNCTION IF EXISTS {FUNCTION_NAME}()")
    op.drop_column("users", "credential_version")
