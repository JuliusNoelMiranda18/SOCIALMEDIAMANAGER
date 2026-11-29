"""llm_calls.reason: why a caption fell back (first failing check, error, budget)

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.add_column("llm_calls", sa.Column("reason", sa.Text))


def downgrade() -> None:
    op.drop_column("llm_calls", "reason")
