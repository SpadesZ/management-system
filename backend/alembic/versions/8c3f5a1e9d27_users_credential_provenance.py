# File Path: backend/alembic/versions/8c3f5a1e9d27_users_credential_provenance.py
# Timestamp: 2026-12-17T22:00:00+08:00
# Version: v0.1

"""users.credential_env, users.credential_policy_version: where an account's credentials were set (round 3, O8-1)

Before this revision a production start trusted every stored password that was not a public example password and
that passed the policy at login. A development run checks no account password and lets anyone sign in with the
example admin password, so an account created there (an ADMIN with a strong password chosen by whoever used the
example password) signed in with full rights once the same database was started in production (M0 audit round 8).

The application now records, for every insert and every change of password_hash (and every role change outside
production), the normalised APP_ENV of the process that wrote it and the password policy version it enforced. A
production-like login accepts only credentials set in a production-like environment. Existing rows get NULL
(unknown): whether a password was set by a development run cannot be told from its hash, so such an account must
have its password set again in production (administrator or python -m app.cli reset-password). The seed admin is
the exception handled at startup: when its password is DEFAULT_ADMIN_PASSWORD, which the production settings check
accepted, it is recorded as set in production.

Revision ID: 8c3f5a1e9d27
Revises: 7a4c9e2d1b68
Create Date: 2026-12-17 22:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8c3f5a1e9d27"
down_revision: Union[str, None] = "7a4c9e2d1b68"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("credential_env", sa.String(length=32), nullable=True))
    op.add_column("users", sa.Column("credential_policy_version", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "credential_policy_version")
    op.drop_column("users", "credential_env")
