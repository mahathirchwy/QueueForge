"""Run one job at a time per process with an isolated, killable handler."""
import logging
import multiprocessing
import signal
import threading
from time import monotonic
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from queueforge.config import get_settings
from queueforge.execution import claim, finish, reconcile, renew
from queueforge.queue import Queue, RedisQueue
from queueforge.tasks import execute


def child(output, name, payload):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    with output:
        output.send(execute(name, payload))


class Worker:
    def __init__(self, engine, queue: Queue, settings):
        self.engine = engine
        self.queue = queue
        self.settings = settings
        self.id = uuid4().hex

    def beat(self, state):
        self.queue.heartbeat(self.id, state, 3 * self.settings.heartbeat_seconds)

    def run_once(self):
        self.beat("idle")
        reconcile(self.engine, self.queue, self.settings)
        key = self.queue.pop()
        if key is None:
            return False
        with self.engine.begin() as conn:
            row = claim(conn, key, self.id, self.settings)
        if row:
            self.run_task(row)
        return True

    def run_task(self, row):
        cfg = self.settings
        self.beat(str(row.id))
        context = multiprocessing.get_context("spawn")
        reader, writer = context.Pipe(duplex=False)
        process = context.Process(target=child, args=(writer, row.name, row.payload), daemon=True)
        limit = monotonic() + cfg.timeout_seconds
        process.start()
        writer.close()
        try:
            while True:
                remaining = limit - monotonic()
                if remaining <= 0:
                    result, error = None, "Execution timeout"
                    break
                if reader.poll(min(cfg.heartbeat_seconds, remaining)):
                    try:
                        result, error = reader.recv()
                    except EOFError:
                        result, error = None, "Handler exited"
                    break
                self.beat(str(row.id))
                with self.engine.begin() as conn:
                    if not renew(conn, row, cfg):
                        finish(conn, row, cfg, expired=True)
                        return
        finally:
            reader.close()
            if process.is_alive():
                process.kill()
            process.join()
            process.close()
        with self.engine.begin() as conn:
            if not finish(conn, row, cfg, result, error):
                finish(conn, row, cfg, expired=True)


def main():
    from redis.exceptions import RedisError

    cfg = get_settings()
    if not cfg.database_url:
        raise SystemExit("Set QUEUEFORGE_DATABASE_URL before starting a worker")
    engine = create_engine(cfg.database_url, pool_pre_ping=True)
    queue = RedisQueue(cfg)
    worker = Worker(engine, queue, cfg)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        while not stop.is_set():
            try:
                if worker.run_once():
                    continue
            except (RedisError, SQLAlchemyError, OSError) as exc:
                logging.warning("Worker will retry after %s", type(exc).__name__)
            stop.wait(min(cfg.poll_seconds, cfg.heartbeat_seconds))
    finally:
        try:
            queue.offline(worker.id)
        except RedisError:
            pass
        queue.client.close()
        engine.dispose()


if __name__ == "__main__":
    main()
