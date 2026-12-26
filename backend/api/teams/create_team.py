import asyncio
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, PositiveInt

from api.auth.signup import Account, Name, passwords


class Person(Account):
    role: Literal["Manager", "Team Member"]


class Team(BaseModel):
    id: PositiveInt | None = None
    name: Name
    manager_id: PositiveInt
    member_ids: list[PositiveInt] = Field(max_length=1000)


def owner(user):
    if user["role"] != "Owner":
        raise HTTPException(403, "Only the workspace owner can do that.")


async def add_person(db, user, data):
    owner(user)
    person = Person.model_validate(data)
    digest = await asyncio.to_thread(passwords.hash, person.password)
    await db.execute("""INSERT INTO users(company_id,name,email,password_hash,role)
        VALUES($1,$2,$3,$4,$5)""", user["company_id"], person.name,
        person.email.lower(), digest, person.role)


async def save_team(db, user, data):
    owner(user)
    team = Team.model_validate(data)
    cid = user["company_id"]
    members = set(team.member_ids)
    ids = members | {team.manager_id}
    people = await db.fetch("SELECT id,role FROM users WHERE company_id=$1 AND id=ANY($2::int[])", cid, list(ids))
    roles = {p["id"]: p["role"] for p in people}
    if roles.get(team.manager_id) != "Manager" or any(roles.get(i) != "Team Member" for i in members):
        raise HTTPException(400, "Select a manager and members from this workspace.")
    if team.id is None:
        tid = await db.fetchval("""INSERT INTO teams(company_id,name,manager_id)
            VALUES($1,$2,$3) RETURNING id""", cid, team.name, team.manager_id)
    else:
        tid = await db.fetchval("""UPDATE teams SET name=$3,manager_id=$4
            WHERE company_id=$1 AND id=$2 RETURNING id""", cid, team.id, team.name, team.manager_id)
        if not tid:
            raise HTTPException(404, "Team unavailable.")
        # Clear obsolete assignments before changing the roster.
        await db.execute("""UPDATE incidents SET assignee_id=NULL,updated_at=now(),version=version+1
            WHERE company_id=$1 AND team_id=$2 AND assignee_id<>ALL($3::int[])""", cid, tid, list(ids))
        await db.execute("""DELETE FROM memberships WHERE company_id=$1 AND team_id=$2
            AND user_id<>ALL($3::int[])""", cid, tid, list(ids))
    await db.executemany("""INSERT INTO memberships(company_id,team_id,user_id)
        VALUES($1,$2,$3) ON CONFLICT DO NOTHING""", [(cid, tid, uid) for uid in ids])
