"""One inference at a time across Resolve, even with multiple worker replicas."""

import asyncio
import json
import logging

import asyncpg
import httpx
from celery.signals import worker_process_shutdown
from assistant.observability import flush, summarize, trace_job
from assistant.broker import app
from assistant.graph import agent
from assistant.jobs import CACHE_SECONDS, finish, stage
from config import DATABASE_URL
from fastapi import HTTPException
from lib.redis_client import redis_client as redis
from anthropic import APIStatusError, APIConnectionError

log = logging.getLogger(__name__)


@worker_process_shutdown.connect
def flush_traces(**kwargs):
    flush()


async def generate(db, job, state, attempt=1):
    with trace_job(job, state, attempt) as summary:
        result = await run_graph(db, job, state)
        summary.update(summarize(result))
        return json.dumps(result, ensure_ascii=False)


async def run_graph(db, job, state):
    await stage(db, job, "Searching source")
    result = {}
    async for event in agent.astream(state, stream_mode="updates"):
        for name, update in event.items():
            result.update(update)
            if name == "search":
                await stage(db, job, "Selecting related files")
            elif name == "read":
                count = len(update["source"]["excerpts"])
                await stage(db, job, f"Analyzing {count} source files and planning")
            elif name == "analyze_and_plan" and update["mode"] == "code":
                await stage(db, job, "Drafting a change")
    # Never copy the entire source tree into the answer cache.
    source = result["source"]
    source["file_count"] = len(source.pop("files"))
    return result


async def guarded(db, job, state, attempt):
    # A separate connection checks cancellation while the graph awaits Claude.
    monitor = await asyncpg.connect(DATABASE_URL, timeout=5, command_timeout=5)
    task = asyncio.create_task(generate(db, job["id"], state, attempt))
    try:
        while not task.done():
            await asyncio.wait([task], timeout=0.4)
            if not await monitor.fetchval(
                "SELECT EXISTS(SELECT 1 FROM ai_jobs WHERE id=$1 AND finished_at IS NULL)",
                job["id"],
            ):
                return None
        return task.result()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await monitor.close()


async def dead(db, job, reason, code):
    if await finish(db, job, "failed", reason, code):
        async with redis.pipeline() as pipe:
            pipe.lpush("ai:dead", job)
            pipe.ltrim("ai:dead", 0, 199)
            pipe.expire("ai:dead", 604800)
            await pipe.execute()


async def failure():
    async with redis.pipeline() as pipe:
        count, _ = (
            await pipe.incr("ai:errors").expire("ai:errors", 60, nx=True).execute()
        )
    if count >= 3:
        await redis.set("ai:breaker", 1, ex=30)


async def execute(db, row):
    job = row["id"]
    raw = await redis.get("ai:input:" + job)
    if not raw:
        await dead(db, job, "Job input expired. Please retry.", 503)
        return
    state = json.loads(raw)
    while True:
        if await redis.exists("ai:breaker"):
            await finish(
                db, job, "failed", "AI is cooling down. Try again shortly.", 503
            )
            return
        attempt = await db.fetchval(
            """UPDATE ai_jobs SET attempts=attempts+1,
            status='running',started_at=coalesce(started_at,now())
            WHERE id=$1 AND finished_at IS NULL RETURNING attempts""",
            job,
        )
        if attempt is None:
            return
        if attempt > 3:
            await dead(db, job, "Retry limit reached.", 503)
            return
        try:
            answer = await guarded(db, row, state, attempt)
        except (
            httpx.TransportError,
            ConnectionError,
            APIStatusError,
            APIConnectionError,
            TimeoutError,
        ) as exc:
            retryable = (
                getattr(exc, "status_code", 500) in (-1, 408, 429)
                or getattr(exc, "status_code", 500) >= 500
            )
            if not retryable:
                status = getattr(exc, "status_code", 400)
                message = {
                    401: "Anthropic rejected the API key. Check backend/.env.",
                    403: "Anthropic access denied. Check model permissions.",
                    404: "Claude model unavailable. Check ANTHROPIC_MODEL.",
                }.get(
                    status,
                    "Anthropic declined the request. Check the model, billing and input size.",
                )
                await finish(db, job, "failed", message, 503)
                return
            if retryable:
                await failure()
            if retryable and attempt < 3 and not await redis.exists("ai:breaker"):
                await stage(db, job, "Retrying model connection")
                delay = 2 ** (attempt - 1)
                if getattr(exc, "status_code", 0) == 429:
                    hint = exc.response.headers.get("retry-after", "")
                    if hint.isdigit():
                        if int(hint) > 30:
                            await dead(
                                db,
                                job,
                                "Anthropic rate limit reached. Retry later.",
                                503,
                            )
                            return
                        delay = max(delay, int(hint))
                await asyncio.sleep(delay)
                continue
            await dead(
                db, job, "Claude is temporarily unavailable. Retry shortly.", 503
            )
            return
        except HTTPException as exc:
            await finish(db, job, "failed", str(exc.detail), exc.status_code)
            return
        except Exception as exc:
            log.error("Inference %s failed (%s)", job, type(exc).__name__)
            await dead(db, job, "AI could not complete this request.", 503)
            return
        if answer is not None:
            await redis.set("ai:out:" + job, answer, ex=200)
            # Publish the answer before other replicas observe a completed job.
            async with db.transaction():
                if await finish(db, job, "succeeded", "Complete"):
                    async with redis.pipeline() as pipe:
                        pipe.delete("ai:errors")
                        pipe.set(
                            "ai:answer:" + row["fingerprint"], answer, ex=CACHE_SECONDS
                        )
                        await pipe.execute()
        return


async def process(job):
    db = await asyncpg.connect(DATABASE_URL, timeout=5, command_timeout=8)
    try:
        # Session-scoped lock is released automatically on worker loss.
        while not await db.fetchval("SELECT pg_try_advisory_lock(710411)"):
            if not await db.fetchval(
                "SELECT EXISTS(SELECT 1 FROM ai_jobs WHERE id=$1 AND finished_at IS NULL AND deadline>now())",
                job,
            ):
                return
            await asyncio.sleep(0.4)
        row = await db.fetchrow(
            """SELECT *,extract(epoch from deadline-now()) AS remaining
                    FROM ai_jobs WHERE id=$1 AND finished_at IS NULL""",
            job,
        )
        if row:
            try:
                async with asyncio.timeout(float(row["remaining"])):
                    await execute(db, row)
            except TimeoutError:
                await failure()
                await dead(db, job, "AI timed out. Try a smaller request.", 504)
            return await db.fetchval("SELECT status FROM ai_jobs WHERE id=$1", job)
    finally:
        await db.close()


@app.task(name="resolve.infer", time_limit=195)
def infer(job):
    async def run():
        try:
            status = await process(job)
            if status in ("failed", "expired"):
                # Flower receives a sanitized failure, never model errors or prompt contents.
                raise RuntimeError("Inference failed. See ai_jobs for status.")
        finally:
            await redis.aclose()

    asyncio.run(run())
