"""Read one reviewed legacy workspace from stdin. Never contacts Supabase."""
import asyncio
import json
import sys

import asyncpg
from argon2 import extract_parameters

from api.teams.create_team import save_team
from config import DATABASE_URL


async def migrate(payload):
    people = payload["users"]
    owners = [p for p in people if p["role"] == "Owner"]
    if len(owners) != 1:
        raise ValueError("Provide exactly one workspace with one owner.")
    name = owners[0]["company_name"].strip()
    if not name or any(p["company_name"].strip() != name for p in people):
        raise ValueError("Review account grouping before import.")
    ids = {}
    db = await asyncpg.connect(DATABASE_URL)
    try:
        async with db.transaction():
            cid = await db.fetchval("INSERT INTO companies(name) VALUES($1) RETURNING id", name)
            for p in people:
                old_id = str(p["id"])
                if old_id in ids:
                    raise ValueError("Duplicate user ID.")
                digest = p["password"]
                extract_parameters(digest)
                ids[old_id] = await db.fetchval("""INSERT INTO users(company_id,name,email,password_hash,role)
                    VALUES($1,$2,$3,$4,$5) RETURNING id""", cid, p["name"], p["email"].strip().lower(),
                    digest, p["role"])
            for team in payload.get("teams", []):
                if team.get("company_name", name).strip() != name:
                    raise ValueError("Team belongs to another workspace.")
                old_manager = str(team["manager_id"])
                members = []
                for member in team["team_members"]:
                    key = str(member["id"] if isinstance(member, dict) else member)
                    if key != old_manager:
                        members.append(ids[key])
                await save_team(db, {"role":"Owner", "company_id":cid}, {
                    "name":team["team_name"], "manager_id":ids[old_manager], "member_ids":members})
    finally:
        await db.close()
    print(f"Imported {len(people)} accounts and {len(payload.get('teams', []))} teams.")


if __name__ == "__main__":
    try:
        asyncio.run(migrate(json.load(sys.stdin)))
    except Exception as error:
        # Avoid logging any personal fields or password hashes.
        sys.exit(f"Import failed ({type(error).__name__}). Check the format and existing emails.")
