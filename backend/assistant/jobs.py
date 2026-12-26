"""Admission, cache isolation and job lifecycle shared by both API replicas."""

import asyncio
import hashlib
import json
import os
from uuid import uuid4

from assistant.broker import app, url
from assistant.observability import summarize, trace_job
from assistant.graph import MODEL
from assistant.index import EMBED
from fastapi import HTTPException
from lib.redis_client import redis_client as redis
from redis.asyncio import from_url

broker = from_url(url, socket_connect_timeout=3, socket_timeout=3)
CAP = max(1, int(os.getenv("AI_MAX_JOBS", "12")))
CACHE_SECONDS = 600


def fingerprint(user, state, room):
    # Include all inference inputs. Bump version on prompt or retrieval changes.
    content = json.dumps(
        ["auto-v2", MODEL, EMBED, user["company_id"], user["id"], room, state],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(content.encode()).hexdigest()


async def announce(row):
    if row and row["run"]:
        await redis.publish(
            f"person:{row['user_id']}",
            json.dumps(
                {"event": "ai.progress", "run": row["run"], "stage": row["stage"]}
            ),
        )


async def stage(db, job, label):
    row = await db.fetchrow(
        """UPDATE ai_jobs SET stage=$2 WHERE id=$1 AND finished_at IS NULL
           RETURNING user_id,run,stage""",
        job,
        label,
    )
    await announce(row)


async def finish(db, job, status, label, code=None):
    row = await db.fetchrow(
        """UPDATE ai_jobs SET status=$2,stage=$3,error_code=$4,finished_at=now()
        WHERE id=$1 AND finished_at IS NULL RETURNING user_id,run,stage""",
        job,
        status,
        label,
        code,
    )
    if row:
        await redis.delete("ai:input:" + job)
        await announce(row)
    return bool(row)


async def expire_jobs(pool):
    rows = await pool.fetch("""UPDATE ai_jobs SET status='expired',finished_at=now(),
        stage='Request timed out. Try again.',error_code=504
        WHERE finished_at IS NULL AND deadline <= now() RETURNING id,user_id,run,stage""")
    for row in rows:
        await redis.delete("ai:input:" + row["id"])
        await announce(row)


async def sweep(pool):
    # Recover slots even when a client, API replica or worker disappeared mid-run.
    import logging

    while True:
        try:
            await expire_jobs(pool)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "AI expiry failed (%s)", type(exc).__name__
            )
        await asyncio.sleep(15)


async def control(pool, user, repo, run, stop=False):
    if not run:
        raise HTTPException(400, "Missing run ID.")
    job = await redis.get(f"ai:run:{user['id']}:{repo}:{run}")
    if not job:
        if stop:
            await redis.set(f"ai:stop:{user['id']}:{repo}:{run}", 1, ex=200)
        return {"stage": None}
    if stop:
        await finish(pool, job, "cancelled", "Run stopped.", 409)
    return {
        "stage": await pool.fetchval(
            "SELECT stage FROM ai_jobs WHERE id=$1 AND user_id=$2", job, user["id"]
        )
    }


async def admit(pool, user, repo, state, room, run, timeout):
    key = fingerprint(user, state, room)
    uid = user["id"]
    await expire_jobs(pool)
    async with pool.acquire() as db, db.transaction():
        # Serialize admission across both replicas. Never hold this lock during inference.
        await db.execute("SELECT pg_advisory_xact_lock(710410)")
        active = await db.fetchval(
            "SELECT id FROM ai_jobs WHERE fingerprint=$1 AND finished_at IS NULL", key
        )
        if active:
            return active, False, None
        cached = await redis.get("ai:answer:" + key)
        if not cached:
            if await redis.exists("ai:breaker"):
                raise HTTPException(
                    503,
                    "AI is cooling down after repeated failures.",
                    headers={"Retry-After": "30"},
                )
            count = await db.fetchval(
                "SELECT count(*) FROM ai_jobs WHERE finished_at IS NULL"
            )
            if count >= CAP or await broker.llen("inference") >= CAP:
                raise HTTPException(
                    429, "AI queue full. Retry shortly.", headers={"Retry-After": "10"}
                )
        job = uuid4().hex
        await db.execute(
            """INSERT INTO ai_jobs(id,company_id,user_id,repo_id,fingerprint,run,deadline)
           VALUES($1,$2,$3,$4,$5,$6,now()+$7 * interval '1 second')""",
            job,
            user["company_id"],
            uid,
            repo,
            key,
            run,
            float(timeout),
        )
        if cached:
            await redis.set("ai:out:" + job, cached, ex=200)
            await finish(db, job, "cached", "Using cached answer")
        else:
            await redis.set("ai:input:" + job, json.dumps(state), ex=200)
    return job, True, cached


async def submit(pool, user, repo, state, room=None, run="", timeout=180):
    job, owner, cached = await admit(pool, user, repo, state, room, run, timeout)
    if run:
        suffix = f"{user['id']}:{repo}:{run}"
        await redis.set("ai:run:" + suffix, job, ex=210)
        if await redis.getdel("ai:stop:" + suffix):
            await finish(pool, job, "cancelled", "Run stopped.", 409)
            raise HTTPException(409, "Run stopped.")
    if cached:
        result = json.loads(cached)
        with trace_job(job, state, attempt=0, cached=True) as summary:
            summary.update(summarize(result))
        return {**result, "cached": True}
    if owner:
        await announce({"user_id": user["id"], "run": run, "stage": "Queued"})
        try:
            await asyncio.to_thread(
                app.send_task, "resolve.infer", args=[job], task_id=job, expires=timeout
            )
        except Exception:
            await finish(pool, job, "failed", "Queue unavailable. Please retry.", 503)
            raise HTTPException(503, "Queue unavailable. Please retry.")
    # Keep the existing HTTP contract. No database connection held while waiting.
    async with asyncio.timeout(timeout + 2):
        while True:
            row = await pool.fetchrow(
                """SELECT status,stage,error_code,deadline<=now() AS expired
                FROM ai_jobs WHERE id=$1""",
                job,
            )
            if not row:
                raise HTTPException(404, "Job unavailable.")
            if row["error_code"]:
                raise HTTPException(row["error_code"], row["stage"])
            if row["status"] in ("succeeded", "cached"):
                answer = await redis.get("ai:out:" + job)
                if answer:
                    return json.loads(answer)
                raise HTTPException(503, "Answer expired. Try again.")
            if row["expired"]:
                await expire_jobs(pool)
            await asyncio.sleep(0.45)
