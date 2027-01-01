import sqlalchemy as sa

metadata = sa.MetaData()


def common_columns():
    return (
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("priority", sa.Integer, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("priority BETWEEN 1 AND 10"),
        sa.CheckConstraint("length(trim(name)) > 0"),
        sa.CheckConstraint("status IN ('Pending','Running','Completed','Failed','Cancelled')"),
    )


jobs = sa.Table(
    "jobs", metadata, *common_columns(),
    sa.Column("payload", sa.JSON, nullable=False),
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
    sa.Index("ix_execution", "status", "requested_at"),
    sa.Index("ix_jobs_created", "created_at", "id"),
)
workflows = sa.Table(
    "workflows", metadata, *common_columns(),
    sa.Column("description", sa.String(2000)),
    sa.Index("ix_workflows_created", "created_at", "id"),
)
members = sa.Table(
    "workflow_jobs", metadata,
    sa.Column("workflow_id", sa.ForeignKey("workflows.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("job_id", sa.ForeignKey("jobs.id"), primary_key=True, index=True),
    sa.Column("position", sa.Integer, nullable=False),
    sa.UniqueConstraint("workflow_id", "position"),
    sa.CheckConstraint("position >= 0"),
)
edges = sa.Table(
    "job_dependencies", metadata,
    sa.Column("workflow_id", sa.Uuid, primary_key=True),
    sa.Column("job_id", sa.Uuid, primary_key=True),
    sa.Column("depends_on", sa.Uuid, primary_key=True),
    sa.Column("position", sa.Integer, nullable=False),
    sa.UniqueConstraint("workflow_id", "position"),
    sa.CheckConstraint("position >= 0"),
    sa.CheckConstraint("job_id <> depends_on"),
    sa.ForeignKeyConstraint(
        ["workflow_id", "job_id"], ["workflow_jobs.workflow_id", "workflow_jobs.job_id"],
        ondelete="CASCADE",
    ),
    sa.ForeignKeyConstraint(
        ["workflow_id", "depends_on"], ["workflow_jobs.workflow_id", "workflow_jobs.job_id"],
        ondelete="CASCADE",
    ),
    sa.Index("ix_dependencies_parent", "workflow_id", "depends_on"),
)
