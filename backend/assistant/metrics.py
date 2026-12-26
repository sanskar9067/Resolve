"""Read-only local operator report. Run with python -m assistant.metrics."""

import asyncio
import json

import asyncpg
from assistant.observability import settings
from assistant.jobs import CAP, broker
from config import DATABASE_URL
from lib.redis_client import redis_client as redis


async def main():
    db = await asyncpg.connect(DATABASE_URL)
    try:
        report = dict(
            await db.fetchrow("""
        SELECT count(*) FILTER (WHERE status='queued') AS queued,
               count(*) FILTER (WHERE status='running') AS running,
               count(*) FILTER (WHERE status='cached') AS cache_hits,
               count(*) FILTER (WHERE status='succeeded') AS generated,
               count(*) FILTER (WHERE status='cancelled') AS cancelled,
               count(*) FILTER (WHERE status IN ('failed','expired')) AS failures,
               coalesce(sum(greatest(0,attempts-1)),0) AS retries,
               percentile_disc(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM finished_at-created_at)::float)
               FILTER (WHERE status='succeeded') AS generated_p95_seconds
        FROM ai_jobs WHERE created_at>=now()-interval '1 hour'""")
        )
        report.update(
            langsmith=settings(),
            capacity=CAP,
            broker_depth=await broker.llen("inference"),
            breaker_seconds=max(0, await redis.ttl("ai:breaker")),
            dead_letters=await redis.llen("ai:dead"),
            redis_memory=(await redis.info("memory"))["used_memory_human"],
        )
        print(json.dumps(report, indent=2))
    finally:
        await db.close()
        await broker.aclose()
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
