import asyncio
import json
import logging
from contextlib import suppress

import asyncpg
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError
from redis.exceptions import RedisError

from api import chat, work_notes
from api import repositories
from api import ai
from api import studio
from api.auth.signup import router
from api.workspace import WRITES, snapshot
from config import ORIGINS
from database.db import lifespan
from lib.redis_client import redis_client
from middleware.auth_access import session_user
from middleware.rate_limiter import limit

app = FastAPI(lifespan=lifespan)
app.include_router(router)
app.include_router(repositories.router)
app.include_router(ai.router)
app.include_router(studio.router)
log = logging.getLogger("uvicorn.error")


@app.get("/health")
async def health():
    await app.state.pool.fetchval("SELECT 1")
    await redis_client.ping()
    return {"ok": True}


async def dispatch(pool, user, action, data):
    if action in WRITES or action == "chat.send":
        await limit("writes", user["id"], 90, 60)
    async with pool.acquire() as db, db.transaction():
        if action == "snapshot":
            return await snapshot(db, user)
        if action == "incident.notes":
            return await work_notes.history(db,user,data)
        if action == "chat.history":
            return await chat.history(db, user, data)
        if action == "chat.send":
            notices = await chat.send(db, user, data)
        elif action in WRITES:
            await WRITES[action](db, user, data)
        else:
            raise HTTPException(400, "Unknown action.")
    # Publish only after commit so other replicas can read the new rows.
    if action == "chat.send":
        async with redis_client.pipeline(transaction=False) as pipe:
            for uid, event in notices.items():
                pipe.publish(f"person:{uid}", json.dumps(event))
            await pipe.execute()
    else:
        await redis_client.publish(f"company:{user['company_id']}", '{"event":"changed"}')
    return {"ok": True}


async def command(ws, user, raw):
    req_id = None
    try:
        request = json.loads(raw)
        if not isinstance(request, dict) or not isinstance(request.get("action"), str):
            raise ValueError()
        req_id = request.get("id")
        await limit("commands", user["id"], 600, 60)
        result = await dispatch(ws.app.state.pool, user, request["action"], request.get("data", {}))
        await ws.send_json({"id": req_id, "data": jsonable_encoder(result)})
        return
    except HTTPException as exc:
        error = exc.detail
    except asyncpg.UniqueViolationError:
        error = "That email, team name or repository already exists."
    except ValidationError as exc:
        problem = exc.errors()[0]
        error = f"{'.'.join(map(str, problem['loc']))} — {problem['msg']}"
    except (ValueError, asyncpg.DataError, asyncpg.IntegrityConstraintViolationError):
        error = "Invalid request. Check your details."
    await ws.send_json({"id": req_id, "error": error})


async def forward(ws, channel, token, user):
    async for message in channel.listen():
        if message["type"] == "message":
            if await redis_client.get("session:" + token) != str(user["id"]):
                return
            await ws.send_text(message["data"])


async def read(ws, token, user):
    while True:
        raw = await ws.receive_text()
        if await redis_client.get("session:" + token) != str(user["id"]):
            return
        await command(ws, user, raw)


async def expiry(token):
    while await redis_client.exists("session:" + token):
        await asyncio.sleep(15)


@app.websocket("/ws")
async def workspace(ws: WebSocket):
    await ws.accept()
    if ws.headers.get("origin") not in ORIGINS:
        await ws.close(4403)
        return
    token = ws.cookies.get("access_token")
    user = await session_user(ws.app.state.pool, token)
    if not user:
        await ws.close(4401)
        return
    try:
        async with redis_client.pubsub() as channel:
            await channel.subscribe(f"company:{user['company_id']}", f"person:{user['id']}")
            # Wait for both subscription acknowledgements before the initial read.
            for _ in range(2):
                await channel.get_message(timeout=None)
            await ws.send_json({"event": "ready"})
            tasks = [asyncio.create_task(job) for job in
                     (read(ws, token, user), forward(ws, channel, token, user), expiry(token))]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
                await ws.close(4401)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    except WebSocketDisconnect:
        pass
    except (RedisError, asyncpg.PostgresError, TimeoutError, OSError):
        log.exception("Workspace connection failed")
        with suppress(RuntimeError, OSError):
            await ws.close(1011)
