import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
from assistant.jobs import broker, sweep
from assistant.observability import flush
from config import DATABASE_URL
from lib.redis_client import redis_client


@asynccontextmanager
async def lifespan(app):
    async with asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=10, command_timeout=10
    ) as pool:
        app.state.pool = pool
        async with pool.acquire() as db, db.transaction():
            # Both replicas start against the same volume.
            await db.execute("SELECT pg_advisory_xact_lock(710401)")
            await db.execute(Path(__file__).with_name("schema.sql").read_text())
        await redis_client.ping()
        cleanup = asyncio.create_task(sweep(pool))
        try:
            yield
        finally:
            cleanup.cancel()
            await asyncio.gather(cleanup, return_exceptions=True)
            await asyncio.to_thread(flush)
            await broker.aclose()
            await redis_client.aclose()
