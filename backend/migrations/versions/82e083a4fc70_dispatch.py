"""Persist one-shot Feishu dispatch reservations."""

import sqlalchemy as sa
from alembic import op

revision = "82e083a4fc70"
down_revision = "3ab796b22b0c"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "studio_dispatches",
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("run", sa.String(), sa.ForeignKey("studio_runs.id"), nullable=False, unique=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("message_id", sa.String(128), nullable=False),
        sa.Column("updated", sa.Float(53), nullable=False),
    )


def downgrade():
    op.drop_table("studio_dispatches")
