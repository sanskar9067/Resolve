from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, HttpUrl, PositiveInt, StringConstraints

from api.auth.signup import Name
from api import work_notes
from api.teams.create_team import add_person, owner, save_team


class Ticket(BaseModel):
    team_id: PositiveInt
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    description: str = Field(default="", max_length=4000)
    priority: Literal["P1", "P2", "P3", "P4"]


class Change(BaseModel):
    id: PositiveInt
    version: PositiveInt
    assignee_id: PositiveInt | None
    status: Literal["Open", "In progress", "Resolved"]


class Repo(BaseModel):
    name: Name
    url: HttpUrl


class Remove(BaseModel):
    id: PositiveInt


async def snapshot(db, user):
    cid = user["company_id"]
    return dict(
        me=dict(user),
        people=await db.fetch("SELECT id,name,email,role FROM users WHERE company_id=$1 ORDER BY name,id", cid),
        teams=await db.fetch("""SELECT t.id,t.name,t.manager_id,array_agg(m.user_id ORDER BY m.user_id) member_ids
            FROM teams t JOIN memberships m ON m.team_id=t.id AND m.company_id=t.company_id
            WHERE t.company_id=$1 GROUP BY t.id ORDER BY t.name""", cid),
        incidents=await db.fetch("SELECT * FROM incidents WHERE company_id=$1 ORDER BY updated_at DESC,id DESC", cid),
        repos=await db.fetch("SELECT id,name,url FROM repositories WHERE company_id=$1 ORDER BY name", cid),
    )


async def create_incident(db, user, data):
    ticket = Ticket.model_validate(data)
    cid = user["company_id"]
    if not await db.fetchval("SELECT 1 FROM teams WHERE company_id=$1 AND id=$2", cid, ticket.team_id):
        raise HTTPException(404, "Select a team in your company.")
    await db.execute("""INSERT INTO incidents(company_id,team_id,reporter_id,title,description,priority)
        VALUES($1,$2,$3,$4,$5,$6)""", cid, ticket.team_id, user["id"],
        ticket.title, ticket.description.strip(), ticket.priority)


async def update_incident(db, user, data):
    change = Change.model_validate(data)
    cid, uid = user["company_id"], user["id"]
    # Serialize against roster changes before locking the ticket.
    team = await db.fetchrow("""SELECT t.* FROM teams t JOIN incidents i ON i.team_id=t.id
        WHERE i.id=$1 AND t.company_id=$2 FOR SHARE OF t""", change.id, cid)
    if not team:
        raise HTTPException(404, "Incident unavailable.")
    ticket = await db.fetchrow("SELECT * FROM incidents WHERE id=$1 AND company_id=$2 FOR UPDATE", change.id, cid)
    if uid != team["manager_id"] and user["role"] != "Owner":
        if not await db.fetchval("""SELECT 1 FROM memberships
                WHERE company_id=$1 AND team_id=$2 AND user_id=$3""", cid, team["id"], uid):
            raise HTTPException(403, "Only the receiving team or owner can assign this incident.")
        if change.status != ticket["status"] and ticket["assignee_id"] != uid:
            raise HTTPException(403, "Only the current assignee, manager or owner can change status.")
    if ticket["version"] != change.version:
        raise HTTPException(409, "This ticket changed. Reopen it to see the latest details.")
    if change.assignee_id and not await db.fetchval("""SELECT 1 FROM memberships
            WHERE company_id=$1 AND team_id=$2 AND user_id=$3""", cid, team["id"], change.assignee_id):
        raise HTTPException(403, "Choose someone on the receiving team.")
    await db.execute("""UPDATE incidents SET assignee_id=$3,status=$4,updated_at=now(),version=version+1
        WHERE company_id=$1 AND id=$2""", cid, change.id, change.assignee_id, change.status)


async def add_repo(db, user, data):
    owner(user)
    repo = Repo.model_validate(data)
    url = repo.url
    if url.scheme != "https" or url.username or url.password or url.query or url.fragment or url.path == "/":
        raise HTTPException(400, "Use an HTTPS repository link without credentials, query or fragment.")
    await db.execute("INSERT INTO repositories(company_id,name,url) VALUES($1,$2,$3)",
                     user["company_id"], repo.name, str(url).rstrip("/"))


async def remove_repo(db, user, data):
    owner(user)
    await db.execute("DELETE FROM repositories WHERE company_id=$1 AND id=$2",
                     user["company_id"], Remove.model_validate(data).id)


WRITES = {"incident.note": work_notes.add, "person.add": add_person, "team.save": save_team, "incident.create": create_incident,
          "incident.update": update_incident, "repo.add": add_repo, "repo.remove": remove_repo}
