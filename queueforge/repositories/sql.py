"""SQLAlchemy Core repositories sharing a caller-managed transaction."""

from uuid import UUID

from sqlalchemy import Connection, select

from queueforge.models.entities import Job, Workflow
from queueforge.models.tables import edges, jobs, members, workflows


class SQLJobRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    def create(self, job: Job) -> Job:
        self.connection.execute(jobs.insert(), job.model_dump())
        return job

    def get(self, job_id: UUID) -> Job | None:
        row = self.connection.execute(select(jobs).where(jobs.c.id == job_id)).mappings().first()
        return Job(**row) if row else None

    def list(self) -> list[Job]:
        query = select(jobs).order_by(jobs.c.created_at, jobs.c.id)
        return [Job(**row) for row in self.connection.execute(query).mappings()]

    def save(self, job: Job) -> Job:
        query = jobs.update().where(jobs.c.id == job.id)
        if job.status == "Cancelled":
            query = query.where(jobs.c.status.in_(["Pending", "Cancelled"]))
        query = query.values(**job.model_dump(exclude={"id"}))
        if not self.connection.execute(query).rowcount:
            if job.status == "Cancelled":
                raise ValueError("Job is no longer pending")
            raise KeyError(job.id)
        return job


class SQLWorkflowRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    def create(self, workflow: Workflow) -> Workflow:
        # Serialize graph changes with dispatch. A dispatched child has fixed prerequisites.
        children = {edge.job_id for edge in workflow.dependencies}
        if children:
            rows = self.connection.execute(
                select(jobs.c.requested_at).where(jobs.c.id.in_(children))
                .order_by(jobs.c.id).with_for_update()
            )
            if any(row.requested_at is not None for row in rows):
                raise ValueError("Cannot add prerequisites after dispatch")
        values = workflow.model_dump(exclude={"job_ids", "dependencies"})
        self.connection.execute(workflows.insert(), values)
        if workflow.job_ids:
            self.connection.execute(members.insert(), [
                dict(workflow_id=workflow.id, job_id=key, position=i)
                for i, key in enumerate(workflow.job_ids)
            ])
        if workflow.dependencies:
            self.connection.execute(edges.insert(), [
                dict(workflow_id=workflow.id, position=i, **edge.model_dump())
                for i, edge in enumerate(workflow.dependencies)
            ])
        return workflow

    def _load(self, row) -> Workflow:
        ids = select(members.c.job_id).where(members.c.workflow_id == row.id).order_by(members.c.position)
        dependencies = (
            select(edges.c.job_id, edges.c.depends_on)
            .where(edges.c.workflow_id == row.id).order_by(edges.c.position)
        )
        return Workflow(
            **row, job_ids=self.connection.scalars(ids).all(),
            dependencies=self.connection.execute(dependencies).mappings().all(),
        )

    def get(self, workflow_id: UUID) -> Workflow | None:
        query = select(workflows).where(workflows.c.id == workflow_id)
        row = self.connection.execute(query).mappings().first()
        return self._load(row) if row else None

    def list(self) -> list[Workflow]:
        query = select(workflows).order_by(workflows.c.created_at, workflows.c.id)
        return [self._load(row) for row in self.connection.execute(query).mappings().all()]
