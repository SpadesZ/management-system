# File Path: backend/alembic/versions/b5e7d2c4a961_users_admin_rule_attestation.py
# Timestamp: 2026-12-18T20:30:00+08:00
# Version: v0.1

"""users.admin_rule_attestation: proof that the stored password meets the administrator rule (round 5)

Owner decision of 2026-12-18: an administrator password has at least 16 characters. A password is checked against
this rule wherever the application has it in plain text (create, update, register, the reset-password CLI, the
seed admin's DEFAULT_ADMIN_PASSWORD, and the production login). Every authenticated request of an ADMIN in a
production-like environment must also be refused when the stored password is not known to meet the rule, and a
bcrypt hash does not tell the length of the password. This column holds an HMAC (keyed from JWT_SECRET_KEY) over
the current password hash, written only after the plain-text password passed the rule; it matches only that hash,
so any other change of password_hash (also with SQL) leaves the account without proof. Existing rows get NULL: an
existing ADMIN must sign in once (a password of 16 characters or more is accepted and recorded) or have its password
set again.

Revision ID: b5e7d2c4a961
Revises: 8c3f5a1e9d27
Create Date: 2026-12-18 20:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b5e7d2c4a961"
down_revision: Union[str, None] = "8c3f5a1e9d27"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("admin_rule_attestation", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "admin_rule_attestation")
