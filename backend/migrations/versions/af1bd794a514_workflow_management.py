"""Keep published history after removing a template and group batch runs."""

import sqlalchemy as sa
from alembic import op

revision = "af1bd794a514"
down_revision = "ba183ef34c20"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("studio_templates", sa.Column("deleted_name", sa.String(60)))
    op.add_column("studio_runs", sa.Column("batch", sa.String(64)))


def downgrade():
    with op.batch_alter_table("studio_runs") as table:
        table.drop_column("batch")
    with op.batch_alter_table("studio_templates") as table:
        table.drop_column("deleted_name")
