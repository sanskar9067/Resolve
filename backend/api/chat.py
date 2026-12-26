from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, PositiveInt, StringConstraints


class Room(BaseModel):
    kind: Literal["team", "dm"]
    target: PositiveInt
    before: PositiveInt | None = None


class Message(Room):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


async def audience(db, user, room):
    cid, uid = user["company_id"], user["id"]
    if room.kind == "team":
        await db.fetchval("SELECT id FROM teams WHERE company_id=$1 AND id=$2 FOR SHARE", cid, room.target)
        rows = await db.fetch("SELECT user_id FROM memberships WHERE company_id=$1 AND team_id=$2",
                              cid, room.target)
        ids = [r["user_id"] for r in rows]
        if uid in ids:
            return ids
    elif uid != room.target and await db.fetchval(
            "SELECT 1 FROM users WHERE company_id=$1 AND id=$2", cid, room.target):
        return [uid, room.target]
    raise HTTPException(403, "Conversation unavailable.")


async def history(db, user, data):
    room = Room.model_validate(data)
    await audience(db, user, room)
    condition = ("team_id=$3" if room.kind == "team" else
                 "((sender_id=$4 AND recipient_id=$3) OR (recipient_id=$4 AND sender_id=$3))")
    args = [user["company_id"], room.before, room.target]
    if room.kind == "dm":
        args.append(user["id"])
    rows = await db.fetch(f"""SELECT id,sender_id,body,created_at FROM messages
        WHERE company_id=$1 AND ($2::int IS NULL OR id<$2) AND {condition}
        ORDER BY id DESC LIMIT 51""", *args)
    return {"messages": rows[:50][::-1], "more": len(rows) > 50}


async def send(db, user, data):
    msg = Message.model_validate(data)
    ids = await audience(db, user, msg)
    await db.execute("""INSERT INTO messages(company_id,sender_id,team_id,recipient_id,body)
        VALUES($1,$2,$3,$4,$5)""", user["company_id"], user["id"],
        msg.target if msg.kind == "team" else None, msg.target if msg.kind == "dm" else None, msg.body)
    # Send only conversation IDs through Redis. Reading text always requires fresh authorization.
    return {uid: {"event": "chat", "kind": msg.kind,
                  "target": user["id"] if msg.kind == "dm" and uid != user["id"] else msg.target}
            for uid in ids}
