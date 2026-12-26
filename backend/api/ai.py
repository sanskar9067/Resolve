import asyncio
import logging
from urllib.parse import quote

from api import chat
from api.repositories import github_path
from assistant.graph import MODEL
from assistant.index import snapshot
from assistant.jobs import submit
from fastapi import APIRouter, HTTPException, Request
from middleware.auth_access import session_user
from middleware.rate_limiter import limit
from pydantic import BaseModel, Field, PositiveInt

router = APIRouter()


class Inquiry(BaseModel):
    repo_id: PositiveInt
    incident_id: PositiveInt | None = None
    room: chat.Room | None = None
    attachments: list[str] = Field(default_factory=list, max_length=4)
    question: str = Field(default="", max_length=1500)


async def context(pool, user, body):
    cid = user["company_id"]
    async with pool.acquire() as db, db.transaction():
        url = await db.fetchval(
            "SELECT url FROM repositories WHERE id=$1 AND company_id=$2",
            body.repo_id,
            cid,
        )
        if not url:
            raise HTTPException(404, "Repository unavailable.")
        project, _ = github_path(url, "")
        incident = None
        if body.incident_id:
            row = await db.fetchrow(
                """SELECT id,title,description,status,priority,team_id
                FROM incidents WHERE id=$1 AND company_id=$2""",
                body.incident_id,
                cid,
            )
            if not row:
                raise HTTPException(404, "Incident unavailable.")
            incident = dict(row)
            incident["description"] = incident["description"][:2000]
        messages = []
        if body.room:
            history = await chat.history(
                db, user, {"kind": body.room.kind, "target": body.room.target}
            )
            left = 2400
            for row in reversed(history["messages"][-30:]):
                text = row["body"][: min(800, left)]
                messages.insert(
                    0, {"id": row["id"], "sender": row["sender_id"], "body": text}
                )
                left -= len(text)
                if left <= 0:
                    break
    return project, incident, messages


@router.post("/assistant")
async def assist(body: Inquiry, request: Request):
    pool = request.app.state.pool
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    user = await session_user(pool, token)
    if not user:
        raise HTTPException(401, "Sign in again.")
    await limit("assistant", user["id"], 10, 60)
    project, incident, messages = await context(pool, user, body)
    if (
        not body.question.strip()
        and not incident
        and not messages
        and not body.attachments
    ):
        raise HTTPException(
            400,
            "Describe the task or choose an incident or conversation with messages.",
        )
    try:
        async with asyncio.timeout(183) as window:
            scope = f"{user['company_id']}:{body.repo_id}"
            sha, snapshot_data = await snapshot(scope, project)
            if any(path not in snapshot_data["files"] for path in body.attachments):
                raise HTTPException(400, "Unknown attached file.")
            result = await submit(
                pool,
                user,
                body.repo_id,
                {
                    "scope": scope,
                    "sha": sha,
                    "project": project,
                    "attachments": list(dict.fromkeys(body.attachments)),
                    "question": body.question,
                    "incident": incident,
                    "messages": messages,
                },
                body.room.model_dump() if body.room else None,
                timeout=max(
                    1, int(window.when() - asyncio.get_running_loop().time() - 3)
                ),
            )
    except HTTPException:
        raise
    except TimeoutError:
        raise HTTPException(
            504, "Analysis timed out. Retry with a more focused request."
        )
    except Exception as exc:
        # Avoid logging prompts, source text or message contents.
        logging.getLogger("uvicorn.error").error(
            "Assistant failure: %s", type(exc).__name__
        )
        raise HTTPException(
            503,
            "Assistant unavailable. Check the worker and Redis, then retry.",
        )
    # Sessions and roster membership may change during generation.
    current = await session_user(pool, token)
    if not current or current["id"] != user["id"]:
        raise HTTPException(401, "Sign in again.")
    await context(pool, current, body)
    source = result["source"]
    proposal = result.get("proposal")
    if proposal and proposal["kind"] == "diff":
        proposal.pop("_updated", None)
        proposal["url"] = (
            f"https://github.com/{project}/blob/{source['sha']}/"
            f"{quote(proposal['path'])}#L{proposal['start']}-L{proposal['end']}"
        )
    return {
        "model": MODEL,
        "cached": result.get("cached", False),
        "mode": result["mode"],
        "plan": result["plan"],
        "sha": source["sha"],
        "findings": result["findings"],
        "proposal": proposal,
        "files": source["file_count"],
        "limited": source["limited"],
        "message_count": len(messages),
        "sources": [
            dict(
                c,
                url=f"https://github.com/{project}/blob/"
                f"{source['sha']}/{quote(c['path'])}#L{c['start']}-L{c['end']}",
            )
            for c in source["excerpts"]
        ],
    }
