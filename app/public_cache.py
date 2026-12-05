import asyncio
from collections import OrderedDict
from time import monotonic

public_cache = OrderedDict()
pending = {}

async def cached(key, load):
    entry = public_cache.get(key)
    if entry and entry[0] > monotonic():
        return entry[1]
    async def fetch():
        try:
            value = await load()
            # enrich explicitly flags a failed public detail lookup.
            if not (isinstance(value,tuple) and value[-1] is True):
                public_cache[key] = (monotonic()+300,value)
                public_cache.move_to_end(key)
                while len(public_cache)>256:
                    public_cache.popitem(last=False)
            return value
        finally:
            pending.pop(key,None)
    if key not in pending:
        pending[key] = asyncio.create_task(fetch())
    return await asyncio.shield(pending[key])
