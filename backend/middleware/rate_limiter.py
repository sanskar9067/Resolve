from fastapi import HTTPException
from lib.redis_client import hit


async def limit(action, identity, maximum, seconds):
    count, ttl = await hit(f"limit:{action}:{identity}", seconds)
    if count > maximum:
        raise HTTPException(429, "Too many attempts.", headers={"Retry-After": str(ttl)})
