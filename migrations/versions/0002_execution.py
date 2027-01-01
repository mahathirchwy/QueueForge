"""Durable dispatch and fenced job execution."""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"

columns = [
    sa.Column("requested_at", sa.DateTime(timezone=True)),
    sa.Column("dispatch_position", sa.Integer),
    sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
    sa.Column("started_at", sa.DateTime(timezone=True)),
    sa.Column("finished_at", sa.DateTime(timezone=True)),
    sa.Column("retry_at", sa.DateTime(timezone=True)),
    sa.Column("lease_until", sa.DateTime(timezone=True)),
    sa.Column("deadline", sa.DateTime(timezone=True)),
    sa.Column("token", sa.Uuid),
    sa.Column("worker_id", sa.String(32)),
    sa.Column("result", sa.JSON),
    sa.Column("error", sa.Text),
]


def upgrade():
    for column in columns:
        op.add_column("jobs", column)
    op.create_index("ix_execution", "jobs", ["status", "requested_at"])


def downgrade():
    op.drop_index("ix_execution", table_name="jobs")
    for column in reversed(columns):
        op.drop_column("jobs", column.name)
