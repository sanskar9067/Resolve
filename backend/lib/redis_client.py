from redis.asyncio import from_url
from config import REDIS_URL

redis_client = from_url(REDIS_URL, decode_responses=True)


async def hit(key, seconds):
    async with redis_client.pipeline(transaction=True) as pipe:
        count, _, ttl = await pipe.incr(key).expire(key, seconds, nx=True).ttl(key).execute()
    return count, ttl
