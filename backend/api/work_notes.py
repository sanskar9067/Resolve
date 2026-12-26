"""Company-wide incident notes. Never take author or company IDs from clients."""

from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints


class TicketRef(BaseModel):
    number: int = Field(ge=100000, le=999999)


class History(TicketRef):
    before: int | None = Field(default=None, gt=0, le=2147483647)


class Note(TicketRef):
    body: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
    ]


async def history(db, user, data):
    request = History.model_validate(data)
    cid = user["company_id"]
    ticket = await db.fetchval(
        "SELECT id FROM incidents WHERE company_id=$1 AND number=$2",
        cid,
        request.number,
    )
    if ticket is None:
        raise HTTPException(404, "Incident unavailable.")
    rows = await db.fetch(
        """SELECT id,author_id,body,created_at FROM work_notes
        WHERE company_id=$1 AND incident_id=$2 AND ($3::int IS NULL OR id<$3)
        ORDER BY id DESC LIMIT 51""",
        cid,
        ticket,
        request.before,
    )
    return {"notes": rows[:50], "more": len(rows) > 50}


async def add(db, user, data):
    note = Note.model_validate(data)
    cid = user["company_id"]
    # Serialize additions and refresh the feed without invalidating assignment edits.
    ticket = await db.fetchval(
        """UPDATE incidents SET updated_at=clock_timestamp()
           WHERE company_id=$1 AND number=$2 RETURNING id""",
        cid,
        note.number,
    )
    if ticket is None:
        raise HTTPException(404, "Incident unavailable.")
    await db.execute(
        """INSERT INTO work_notes(company_id,incident_id,author_id,body)
           VALUES($1,$2,$3,$4)""",
        cid,
        ticket,
        user["id"],
        note.body,
    )
