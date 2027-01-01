"""Transactional state transitions. All clocks use UTC."""
from datetime import timedelta
from uuid import uuid4

import sqlalchemy as sa

from queueforge.models.entities import utc_now
from queueforge.models.tables import jobs, edges
from queueforge.queue import Queue

j = jobs.c


def now(conn):
    if conn.dialect.name == "postgresql":
        return conn.scalar(sa.select(sa.func.clock_timestamp()))
    return utc_now()


def dispatch(conn, ids):
    # Lock in canonical order, but publish ties in caller order.
    locked = conn.execute(sa.select(j.id, j.status, j.requested_at)
                          .where(j.id.in_(ids)).order_by(j.id).with_for_update())
    fresh = {row.id for row in locked if row.status == "Pending" and not row.requested_at}
    timestamp = now(conn)
    for position, key in enumerate(ids):
        if key in fresh:
            conn.execute(jobs.update().where(j.id == key, j.status == "Pending",
                                             j.requested_at.is_(None))
                         .values(requested_at=timestamp, dispatch_position=position))
    return len(fresh)


def eligible(timestamp):
    parent = jobs.alias()
    blocked = sa.select(edges.c.job_id).join(parent, parent.c.id == edges.c.depends_on).where(
        parent.c.status != "Completed")
    return sa.and_(j.status == "Pending", j.requested_at.is_not(None),
                   sa.or_(j.retry_at.is_(None), j.retry_at <= timestamp),
                   j.id.not_in(blocked))


def ready(conn):
    query = sa.select(j.id, j.priority).where(eligible(now(conn))).order_by(
        j.priority.desc(), sa.func.coalesce(j.retry_at, j.requested_at),
        j.dispatch_position, j.id)
    return [(row.id, row.priority) for row in conn.execute(query)]


def claim(conn, key, worker, settings):
    timestamp = now(conn)
    query = jobs.update().where(j.id == key, eligible(timestamp)).values(
        status="Running", token=uuid4(), worker_id=worker, attempts=j.attempts + 1,
        updated_at=timestamp, started_at=timestamp, retry_at=None,
        deadline=timestamp + timedelta(seconds=settings.timeout_seconds),
        lease_until=timestamp + timedelta(seconds=3 * settings.heartbeat_seconds))
    return conn.execute(query.returning(jobs)).first()


def guard_time(conn, timestamp):
    # Re-evaluate expiry inside the UPDATE even if it waited for a row lock.
    return sa.func.clock_timestamp() if conn.dialect.name == "postgresql" else timestamp


def owned(row, timestamp):
    return sa.and_(j.id == row.id, j.status == "Running", j.token == row.token,
                   j.lease_until > timestamp, j.deadline > timestamp)


def renew(conn, row, settings):
    timestamp = now(conn)
    return conn.execute(jobs.update().where(owned(row, guard_time(conn, timestamp))).values(
        lease_until=timestamp + timedelta(seconds=3 * settings.heartbeat_seconds))).rowcount


def finish(conn, row, settings, result=None, error=None, *, expired=False):
    timestamp = now(conn)
    guard = owned(row, guard_time(conn, timestamp))
    if expired:
        guard = sa.and_(j.id == row.id, j.status == "Running", j.token == row.token,
                        sa.or_(j.lease_until <= timestamp, j.deadline <= timestamp))
        error = sa.case((j.deadline <= timestamp, "Execution timeout"), else_="Lease expired")
    retry = error is not None and row.attempts <= settings.max_retries
    retry_at = None
    if retry:
        delay = min(3600, settings.backoff_seconds * 2 ** min(row.attempts - 1, 32))
        retry_at = timestamp + timedelta(seconds=delay)
    status = "Pending" if retry else ("Failed" if error is not None else "Completed")
    return conn.execute(jobs.update().where(guard).values(
        status=status, updated_at=timestamp, finished_at=None if retry else timestamp,
        token=None, lease_until=None, deadline=None, retry_at=retry_at,
        error=error, result=result)).rowcount


def reconcile(engine, queue: Queue, settings):
    with engine.begin() as conn:
        timestamp = now(conn)
        expired = sa.select(jobs).where(j.status == "Running", sa.or_(
            j.lease_until <= timestamp, j.deadline <= timestamp)).with_for_update(skip_locked=True)
        for row in conn.execute(expired).all():
            finish(conn, row, settings, expired=True)
        batch = ready(conn)
    queue.publish(batch)
