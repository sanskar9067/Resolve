"""Run via python -m tests.queue_integration ONLY in disposable Compose with RESOLVE_TEST=1."""

import asyncio
import json
import os
import secrets
import time
from unittest.mock import AsyncMock, patch

import asyncpg
import httpx
from assistant.index import EMBED
from assistant import jobs, worker
from config import DATABASE_URL
from fastapi import HTTPException
from lib.redis_client import redis_client as redis


async def main():
    assert os.getenv("RESOLVE_TEST") == "1" and os.getenv("ISOLATED_QUEUE") == "1"
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=6)
    tag = secrets.token_hex(10)
    cid = await pool.fetchval(
        "insert into companies(name) values($1) returning id", tag
    )
    repo = await pool.fetchval(
        "insert into repositories(company_id,name,url) values($1,'demo','https://github.com/example/demo') returning id",
        cid,
    )
    sha = "a" * 40
    scope = f"{cid}:{repo}"
    await redis.set(f"studio:head:{scope}:example/demo", sha, ex=300)
    await redis.set(
        f"ai:v1:{scope}:{sha}:{EMBED}",
        json.dumps(
            {
                "files": {"demo.py": "x = 5"},
                "chunks": [{"path": "demo.py", "start": 1, "end": 1, "text": "x = 5"}],
                "limited": False,
            }
        ),
        ex=300,
    )

    async def account(i):
        token = secrets.token_hex(20)
        uid = await pool.fetchval(
            """insert into users(company_id,name,email,password_hash,role)
            values($1,'Demo',$2,'disabled','Team Member') returning id""",
            cid,
            f"{tag}{i}@example.org",
        )
        await redis.set("session:" + token, uid, ex=360)
        return {"id": uid, "company_id": cid}, {"Authorization": "Bearer " + token}

    user, headers = await account(0)
    data = {
        "repo_id": repo,
        "mode": "analysis",
        "question": "What is at line 1 of demo.py?",
    }
    async with httpx.AsyncClient(timeout=50) as client:

        async def post(i, body, auth=headers, studio=False):
            return await client.post(
                f"http://backend{1 + i % 2}:8000/assistant"
                + ("/studio" if studio else ""),
                json=body,
                headers=auth,
            )

        async with pool.acquire() as db:
            await db.execute("select pg_advisory_lock(710411)")
            try:
                pending = [asyncio.create_task(post(i, data)) for i in range(3)]
                await asyncio.sleep(1)
                assert (
                    await pool.fetchval(
                        "select count(*) from ai_jobs where company_id=$1", cid
                    )
                    == 1
                )
            finally:
                await db.execute("select pg_advisory_unlock(710411)")
        responses = await asyncio.gather(*pending)
        for r in responses:
            assert (
                r.status_code == 200 and "x = 5" in r.json()["findings"]["explanation"]
            ), r.text[:200]
        t = time.monotonic()
        assert (await post(1, data)).status_code == 200
        assert (
            await pool.fetchval(
                "select count(*) from ai_jobs where company_id=$1 and status='cached'",
                cid,
            )
            == 1
        )
        print(
            "PASS dedup, Redis cache across replicas, cached ms",
            round((time.monotonic() - t) * 1000),
        )
        for i in range(6):
            assert (await post(i, data)).status_code == 200
        r = await post(
            0,
            {"repo_id": repo, "action": "run", "text": "test", "run": "limited"},
            studio=True,
        )
        assert r.status_code == 429 and r.headers.get("retry-after"), r.text[:150]
        print("PASS shared limiter 10/min across both routes")
        repeat_user, auth = await account(1000)
        body = dict(action="run", repo_id=repo, text=data["question"])

        async def studio_turn(seq, expected_hit):
            t = time.monotonic()
            response = await post(seq, {**body, "run": f"repeat-{seq}"}, auth, True)
            assert response.status_code == 200, response.text[:150]
            task = response.json()
            assert "_last_request" not in task
            body.update(task=task["id"], revision=task["revision"])
            turn = task["turns"][-1]
            assert turn["cached"] is expected_hit, seq
            print(
                "Studio",
                seq,
                "cached",
                expected_hit,
                "ms",
                round((time.monotonic() - t) * 1000),
            )
            return turn

        await studio_turn(0, False)
        await studio_turn(1, True)
        await studio_turn(2, True)
        save = await post(
            1,
            {**body, "action": "save", "path": "demo.py", "text": "x = 27"},
            auth,
            True,
        )
        body["revision"] = save.json()["revision"]
        assert "x = 27" in (await studio_turn(3, False))["findings"]["explanation"]
        await studio_turn(4, True)
        key = await pool.fetchval(
            "select fingerprint from ai_jobs where user_id=$1 order by created_at desc limit 1",
            repeat_user["id"],
        )
        await redis.pexpire("ai:answer:" + key, 1)
        await asyncio.sleep(0.03)
        await studio_turn(5, False)
        body["text"] = "What is on line 1 of demo.py?"
        await studio_turn(6, False)
        await studio_turn(7, True)
        print("PASS same-task repeats, draft invalidation, expiry and follow-ups")
        accounts = [await account(i + 1) for i in range(jobs.CAP + 1)]
        async with pool.acquire() as db:
            await db.execute("select pg_advisory_lock(710411)")
            try:
                start = time.monotonic()
                calls = [
                    asyncio.create_task(
                        post(
                            i,
                            {
                                "repo_id": repo,
                                "action": "run",
                                "text": data["question"],
                                "run": "load",
                            },
                            auth,
                            True,
                        )
                    )
                    for i, (_, auth) in enumerate(accounts)
                ]
                for _ in range(100):
                    if sum(t.done() for t in calls):
                        break
                    await asyncio.sleep(0.05)
                assert (
                    await pool.fetchval(
                        "select count(*) from ai_jobs where company_id=$1 and finished_at is null",
                        cid,
                    )
                    == jobs.CAP
                )
                assert (
                    sum(t.done() and t.result().status_code == 429 for t in calls) == 1
                )
                await asyncio.gather(
                    *(
                        post(
                            i,
                            {"repo_id": repo, "action": "stop", "run": "load"},
                            auth,
                            True,
                        )
                        for i, (_, auth) in enumerate(accounts)
                    )
                )
                codes = [t.status_code for t in await asyncio.gather(*calls)]
                assert codes.count(409) == jobs.CAP, codes
                print(
                    "PASS burst, bounded queue, cross-replica stop",
                    len(codes),
                    "requests in",
                    round(time.monotonic() - start, 2),
                    "s",
                )
            finally:
                await db.execute("select pg_advisory_unlock(710411)")
        for _ in range(100):
            if not await jobs.broker.llen("inference"):
                break
            await asyncio.sleep(0.1)
        state = {"question": tag}
        job, _, _ = await jobs.admit(pool, user, repo, state, None, "", 30)
        with patch.object(worker, "guarded", AsyncMock(side_effect=ConnectionError())):
            await worker.process(job)
        assert await pool.fetchval("select attempts from ai_jobs where id=$1", job) == 3
        assert await redis.lindex("ai:dead", 0) == job
        try:
            await jobs.admit(pool, user, repo, state, None, "", 30)
            raise AssertionError("breaker missing")
        except HTTPException as e:
            assert e.status_code == 503
        finally:
            await redis.delete("ai:breaker", "ai:errors")
        print("PASS injected outage, 3 attempts, dead-letter queue, breaker")
        short, _, _ = await jobs.admit(pool, user, repo, state, None, "", 0.1)
        await asyncio.sleep(0.2)
        await jobs.expire_jobs(pool)
        assert (
            await pool.fetchval("select error_code from ai_jobs where id=$1", short)
            == 504
        )
        print("PASS deadline")
    await pool.close()
    await redis.aclose()
    await jobs.broker.aclose()


if __name__ == "__main__":
    asyncio.run(main())
