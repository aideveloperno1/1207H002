"""Only public job information belongs in this process-local cache."""
import asyncio
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic


@dataclass
class Bundle:
    root: object
    sources: dict
    summary: dict
    checked_at: str
    expires: float
    check: dict | None = None
    retry_after: float = 0
    decision: object | None = None


cache = OrderedDict()
pending = {}


def current(key):
    entry = cache.get(key)
    if entry and monotonic() < entry.expires:
        cache.move_to_end(key)
        return entry
    cache.pop(key, None)


def save(key, bundle):
    cache[key] = bundle
    cache.move_to_end(key)
    while len(cache) > 128:
        cache.popitem(last=False)


async def shared(key, factory):
    task = pending.get(key)
    if task is None:
        async def run():
            try:
                return await factory()
            finally:
                pending.pop(key, None)
        task = pending[key] = asyncio.create_task(run())
    return await asyncio.shield(task)
