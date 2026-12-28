"""Reserve approved Jira edits before sending them."""

import sqlalchemy as sa
from alembic import op

revision = "ba183ef34c20"
down_revision = "82e083a4fc70"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "jira_changes",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("fingerprint", sa.String(64), unique=True),
        sa.Column("slot", sa.String(64), unique=True),
        sa.Column("owner", sa.String(64), nullable=False),
        sa.Column("issue", sa.String(50), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("proof", sa.JSON(), nullable=False),
        sa.Column("created", sa.Float(53), nullable=False),
        sa.Column("updated", sa.Float(53), nullable=False),
    )


def downgrade():
    op.drop_table("jira_changes")
