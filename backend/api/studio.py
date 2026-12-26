"""Private, commit-pinned coding sessions. No checkout, shell or remote writes."""

import asyncio
import difflib
import json
import logging
from typing import Literal

from api.ai import Inquiry, context
from api.chat import Room
from assistant.graph import MODEL
from assistant.index import snapshot
from assistant.jobs import control, fingerprint, submit
from lib.redis_client import redis_client as redis
from fastapi import APIRouter, HTTPException, Request
from middleware.auth_access import session_user
from middleware.rate_limiter import limit
from pydantic import BaseModel, Field, PositiveInt

router = APIRouter()


class Command(BaseModel):
    action: Literal[
        "list", "open", "run", "save", "accept", "reject", "delete", "progress", "stop"
    ]
    repo_id: PositiveInt
    task: PositiveInt | None = None
    revision: int = 0
    attachments: list[str] = Field(default_factory=list, max_length=4)
    incident_id: PositiveInt | None = None
    room: Room | None = None
    path: str = Field("", max_length=1024)
    text: str = Field("", max_length=131072)
    sha: str = Field("", pattern="^([a-f0-9]{40})?$")
    run: str = Field("", pattern="^[a-zA-Z0-9-]{0,64}$")


def history_before(turns, end):
    return [
        {
            "request": t["question"][:400],
            "assessment": t["findings"]["explanation"][:350],
            "decision": t["decision"],
            "sources": [c["path"] for c in t["sources"][:4]],
            "plan": t.get("plan", [])[:4],
            "change": (t["proposal"] or {}).get("text", "")[:550],
        }
        for t in turns[max(0, end - 3) : end]
    ]


async def prepare_history(user, data, state):
    """For a consecutive retry, look up the original request before its answer was appended."""
    turns = data["turns"]
    room = data["room"]
    end = len(turns)
    previous = data.get("_last_request")
    if (
        turns
        and turns[-1]["decision"] == "none"
        and turns[-1]["mode"] == "analysis"
        and (not state["question"] or turns[-1]["question"] == state["question"])
    ):
        cutoff = previous["end"] if previous else end - 1
        # Rebuild the exact input from current authorized context. Comparing just
        # question text would risk reusing results after a chat or draft changed.
        candidate = {**state, "history": history_before(turns, cutoff)}
        key = fingerprint(user, candidate, room)
        if previous is None or key == previous["key"]:
            saved = await redis.get("ai:answer:" + key)
            # Pre-upgrade tasks lack the private marker. Require their original
            # answer as well as a hit for the full reconstructed request.
            if saved and (
                previous or json.loads(saved)["findings"] == turns[-1]["findings"]
            ):
                state["history"] = candidate["history"]
                return {"key": key, "end": cutoff}
    state["history"] = history_before(turns, end)
    return {"key": fingerprint(user, state, room), "end": end}


def diff(path, base, text):
    lines = difflib.unified_diff(
        base.splitlines(True),
        text.splitlines(True),
        fromfile="a/" + path,
        tofile="b/" + path,
    )
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in lines
    )


def apply_change(data, cmd, files):
    latest = data["turns"][-1] if data["turns"] else {}
    pending = latest.get("decision") == "pending"
    if cmd.action in ("accept", "reject"):
        if not pending:
            raise HTTPException(409, "This proposal has already been reviewed.")
        latest["decision"] = "accepted" if cmd.action == "accept" else "rejected"
        new = latest["proposal"].pop("_updated", None)
        if cmd.action == "reject":
            return
        if new is None:
            raise HTTPException(400, "Review this snippet manually in the editor.")
        path = latest["proposal"]["path"]
    else:
        if pending:
            raise HTTPException(409, "Review the pending change first.")
        path, new = cmd.path, cmd.text
    if path not in files or len(new) > 131072 or "\x00" in new:
        raise HTTPException(400, "Select a valid source file of at most 128 KiB.")
    if new == files[path]:
        data["drafts"].pop(path, None)
    else:
        data["drafts"][path] = new


@router.post("/assistant/studio")
async def studio(cmd: Command, request: Request):
    pool = request.app.state.pool
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    user = await session_user(pool, token)
    if not user:
        raise HTTPException(401, "Sign in again.")
    uid, cid = user["id"], user["company_id"]
    if cmd.action in ("progress", "stop"):
        await limit("ai-control", uid, 150, 60)
        return await control(pool, user, cmd.repo_id, cmd.run, cmd.action == "stop")
    if cmd.action == "run":
        await limit("assistant", uid, 10, 60)
        if not cmd.run or len(cmd.text) > 3000:
            raise HTTPException(
                400, "Provide a run ID and a task of up to 3,000 characters."
            )
    started = asyncio.get_running_loop().time()
    await limit("studio", uid, 100, 60)
    ids = (cid, uid, cmd.repo_id)
    if cmd.action == "list":
        records = await pool.fetch(
            """SELECT id,title,updated_at,payload->'room' as room FROM assistant_tasks
            WHERE company_id=$1 AND user_id=$2 AND repo_id=$3 ORDER BY updated_at DESC LIMIT 100""",
            *ids,
        )
        allowed = {
            r["team_id"]
            for r in await pool.fetch(
                "SELECT team_id FROM memberships WHERE company_id=$1 AND user_id=$2",
                cid,
                uid,
            )
        }
        tasks = []
        for r in records:
            room = json.loads(r["room"] or "null")
            if not room or room["kind"] != "team" or room["target"] in allowed:
                tasks.append(
                    {"id": r["id"], "title": r["title"], "updated": r["updated_at"]}
                )
        return {"tasks": tasks}
    record = None
    if cmd.task:
        record = await pool.fetchrow(
            """SELECT * FROM assistant_tasks
            WHERE company_id=$1 AND user_id=$2 AND repo_id=$3 AND id=$4""",
            *ids,
            cmd.task,
        )
        if not record:
            raise HTTPException(404, "Task unavailable.")
        if cmd.action != "open" and cmd.revision != record["revision"]:
            raise HTTPException(
                409, "Task changed in another tab. Reopen it before continuing."
            )
        if cmd.action == "delete":
            await pool.execute(
                "DELETE FROM assistant_tasks WHERE id=$1 AND user_id=$2 AND revision=$3",
                cmd.task,
                uid,
                cmd.revision,
            )
            return {"deleted": True}
        data = json.loads(record["payload"])
    else:
        data = {
            "sha": "",
            "drafts": {},
            "turns": [],
            "incident_id": cmd.incident_id,
            "room": cmd.room.model_dump() if cmd.room else None,
        }
    query = Inquiry(
        repo_id=cmd.repo_id,
        incident_id=data["incident_id"],
        room=data["room"],
    )
    project, incident, messages = await context(pool, user, query)
    scope = f"{cid}:{cmd.repo_id}"
    try:
        sha, base = await snapshot(scope, project, data["sha"])
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "Could not read the GitHub snapshot. Try again.")
    if cmd.sha and sha != cmd.sha and cmd.action != "open":
        raise HTTPException(
            409, "The branch changed. Start a new task to load its latest revision."
        )
    data["sha"] = sha
    files = base["files"]
    title = record["title"] if record else ""
    task = cmd.task
    revision = record["revision"] if record else 0
    if cmd.action == "run":
        if (
            not cmd.text.strip()
            and not incident
            and not messages
            and not cmd.attachments
        ):
            raise HTTPException(
                400,
                "Enter a task of up to 3,000 characters or attach files, an incident or a discussion.",
            )
        if data["turns"] and data["turns"][-1]["decision"] == "pending":
            raise HTTPException(409, "Review the pending change first.")
        if any(p not in files for p in cmd.attachments):
            raise HTTPException(400, "Unknown source file.")
        question = cmd.text.strip() or (
            "Investigate the attached incident"
            if incident
            else "Review the attached context"
        )
        state = {
            "scope": scope,
            "project": project,
            "sha": sha,
            "drafts": data["drafts"],
            "attachments": list(dict.fromkeys(cmd.attachments)),
            "question": cmd.text.strip(),
            "incident": incident,
            "messages": messages,
        }
        data["_last_request"] = await prepare_history(user, data, state)
        try:
            result = await submit(
                pool,
                user,
                cmd.repo_id,
                state,
                data["room"],
                cmd.run,
                max(1, int(180 - (asyncio.get_running_loop().time() - started))),
            )
        except HTTPException:
            raise
        except TimeoutError:
            raise HTTPException(504, "AI request timed out. Please retry.")
        except Exception as exc:
            logging.getLogger("uvicorn.error").error(
                "Studio run failed: %s", type(exc).__name__
            )
            raise HTTPException(
                503, "The run could not finish. Check the AI worker and retry."
            )
        if not await session_user(pool, token):
            raise HTTPException(401, "Sign in again.")
        await context(pool, user, query)
        proposal = result.get("proposal")
        data["turns"].append(
            {
                "question": question,
                "mode": result["mode"],
                "plan": result["plan"],
                "attachments": list(dict.fromkeys(cmd.attachments)),
                "model": MODEL,
                "messages": len(messages),
                "cached": result.get("cached", False),
                "findings": result["findings"],
                "sources": result["source"]["excerpts"],
                "proposal": proposal,
                "decision": "pending"
                if proposal and proposal["kind"] == "diff"
                else "none",
            }
        )
        title = title or question[:75]
    elif cmd.action in ("accept", "reject", "save"):
        apply_change(data, cmd, files)
        title = title or "Edit " + cmd.path
    elif cmd.action != "open":
        raise HTTPException(400, "Select a task.")
    if cmd.action != "open":
        serialized = json.dumps(data, ensure_ascii=False)
        if len(serialized) > 4000000:
            raise HTTPException(
                413, "Task is too large. Export changes and start a new task."
            )
        if task:
            revision = await pool.fetchval(
                """UPDATE assistant_tasks SET payload=$1,revision=revision+1,updated_at=now()
                WHERE id=$2 AND user_id=$3 AND revision=$4 RETURNING revision""",
                serialized,
                task,
                uid,
                revision,
            )
            if not revision:
                raise HTTPException(409, "This task changed. Reopen it and retry.")
        else:
            task = await pool.fetchval(
                """INSERT INTO assistant_tasks(company_id,user_id,repo_id,title,payload)
                    VALUES($1,$2,$3,$4,$5) RETURNING id""",
                *ids,
                title,
                serialized,
            )
            revision = 1
    data.pop("_last_request", None)
    for turn in data["turns"]:
        if turn.get("proposal"):
            turn["proposal"].pop("_updated", None)
    return dict(
        **data,
        id=task,
        title=title,
        revision=revision,
        project=project,
        model=MODEL,
        files=files if cmd.action == "open" else None,
        limited=base["limited"],
        patches={
            path: diff(path, files[path], new) for path, new in data["drafts"].items()
        },
    )
