"""Redis stores ready IDs only. SQL owns durable intent and leases."""
from typing import Protocol
from uuid import UUID


class Queue(Protocol):
    def publish(self, rows: list[tuple[UUID, int]]) -> None: ...
    def pop(self) -> UUID | None: ...
    def heartbeat(self, worker: str, state: str, ttl: int) -> None: ...
    def offline(self, worker: str) -> None: ...


# A set suppresses duplicate publications during reconciliation. Lists preserve
# insertion order even when several dispatchers publish the same batch.
PUBLISH = """
for i=1,#ARGV,2 do
    if redis.call('SADD',KEYS[1],ARGV[i]) == 1 then
        redis.call('RPUSH',KEYS[12-tonumber(ARGV[i+1])],ARGV[i])
    end
end
"""
POP = """
for i=2,#KEYS do
    local id = redis.call('LPOP',KEYS[i])
    if id then
        redis.call('SREM',KEYS[1],id)
        return id
    end
end
"""


class RedisQueue:
    def __init__(self, settings):
        from redis import Redis

        self.client = Redis.from_url(settings.redis_url, decode_responses=True,
                                     socket_timeout=2, socket_connect_timeout=2)
        prefix = settings.redis_prefix + ":"
        self.keys = [prefix + "ready"] + [prefix + str(i) for i in range(10, 0, -1)]
        self.workers = prefix + "worker:"

    def publish(self, rows):
        if rows:
            args = [str(value) for row in rows for value in row]
            self.client.eval(PUBLISH, len(self.keys), *self.keys, *args)

    def pop(self):
        value = self.client.eval(POP, len(self.keys), *self.keys)
        return UUID(value) if value else None

    def heartbeat(self, worker, state, ttl):
        self.client.set(self.workers + worker, state, ex=ttl)

    def offline(self, worker):
        self.client.delete(self.workers + worker)

    def health(self):
        for key in self.client.scan_iter(match=self.workers + "*"):
            state = self.client.get(key)
            if state:
                yield {"worker_id": key[len(self.workers):], "state": state}

    def queued(self):
        return {UUID(key) for key in self.client.smembers(self.keys[0])}
