"""Integration test. Only execute inside an isolated Compose stack, see README."""
import asyncio
import json
import os
import secrets
from contextlib import AsyncExitStack

import httpx
from redis.asyncio import from_url
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

ORIGIN = "http://localhost:3000"
SUFFIX = secrets.token_hex(5)
PASSWORD = secrets.token_urlsafe(16)


def account(name):
    return dict(name=name, email=f"{name.lower()}.{SUFFIX}@example.com", password=PASSWORD)


class Client:
    def __init__(self, ws, http):
        self.ws, self.http = ws, http
        self.events = []

    async def receive(self):
        return json.loads(await asyncio.wait_for(self.ws.recv(), 5))

    async def call(self, action="snapshot", fail=False, **data):
        await self.ws.send(json.dumps({"id": 1, "action": action, "data": data}))
        while True:
            msg = await self.receive()
            if "event" in msg:
                self.events.append(msg)
                continue
            assert ("error" in msg) == fail, (action, msg.get("error"))
            return msg.get("data")

    async def notice(self, event):
        while not any(m["event"] == event for m in self.events):
            self.events.append(await self.receive())
        self.events.clear()


async def main():
    if os.environ.get("RESOLVE_TEST") != "1":
        raise SystemExit("Use the disposable test stack described in README.md.")
    async with AsyncExitStack() as stack:
        redis = await stack.enter_async_context(from_url(os.environ["REDIS_URL"]))

        async def client(name, host="nginx", owner=False):
            http = await stack.enter_async_context(httpx.AsyncClient(base_url="http://nginx"))
            details = account(name)
            if owner:
                # Exercise real OTP consumption without sending mail.
                await redis.set("otp:" + details["email"], "481726", ex=60)
                payload = dict(**details, otp=481726, company_name="Same display name")
                response = await http.post("/api/auth/verify-otp", json=payload)
                assert response.is_success, response.text
                assert (await http.post("/api/auth/verify-otp", json=payload)).status_code == 400
            result = await http.post("/api/auth/login", json=details)
            assert result.is_success and "access_token" not in result.text, result.status_code
            cookie = "access_token=" + http.cookies["access_token"]
            ws = await stack.enter_async_context(connect("ws://" + host + "/ws", origin=ORIGIN,
                                                          additional_headers={"Cookie": cookie}))
            connection = Client(ws, http)
            assert (await connection.receive())["event"] == "ready"
            return connection

        a = await client("Alice", owner=True)
        b = await client("Bob", owner=True)
        for name in ("Max","Julie","Sam","Tom","Kim"):
            await a.call("person.add", role="Manager" if name in ("Max","Julie") else "Team Member", **account(name))
        ids = {p["name"]: p["id"] for p in (await a.call())["people"]}
        assert len(ids) == 6
        await a.call("team.save", name="Infra", manager_id=ids["Max"], member_ids=[ids["Sam"], ids["Kim"]])
        await a.call("team.save", name="Sales", manager_id=ids["Julie"], member_ids=[ids["Tom"]])
        infra, sales = (await a.call())["teams"]
        manager = await client("Max", "backend1:8000")
        sam = await client("Sam")
        tom = await client("Tom", "backend2:8000")
        julie = await client("Julie")
        await sam.call("person.add", fail=True, role="Manager", **account("Fake"))
        await manager.call("team.save", fail=True, name="X", manager_id=ids["Max"], member_ids=[])
        await b.call("team.save", fail=True, name="X", manager_id=ids["Max"], member_ids=[])
        print("PASS signup, OTP replay, cookie login, roles, two companies, two teams")
        ticket = dict(title="Cross-team report", priority="P1", team_id=infra["id"])
        await b.call("incident.create", fail=True, **ticket)
        await tom.call("incident.create", **ticket)
        await manager.notice("changed")
        issue = (await manager.call())["incidents"][0]
        assert issue["reporter_id"] == ids["Tom"]
        number=issue["number"]
        assert 100000 <= number <= 999999
        await b.call("incident.notes",number=number,fail=True)
        await b.call("incident.note",number=number,body="not allowed",fail=True)
        await tom.call("incident.note",number=number,body="   ",fail=True)
        await tom.call("incident.note",number=number,author_id=ids["Max"],company_id=-1,body="  Reproduced in Sales  ")
        await manager.notice("changed")
        first=(await manager.call("incident.notes",number=number))["notes"]
        assert len(first)==1 and first[0]["author_id"]==ids["Tom"] and first[0]["body"]=="Reproduced in Sales"
        await sam.call("incident.note",number=number,body="Investigating")
        notes=(await julie.call("incident.notes",number=number))["notes"]
        assert len(notes)==2 and notes[0]["body"]=="Investigating"
        assert (await tom.call("incident.notes",number=number,before=notes[0]["id"]))["notes"]==first
        print("PASS cross-team notes, author, pagination, validation and organization isolation")
        update = dict(id=issue["id"], version=1, status="In progress", assignee_id=ids["Sam"])
        for forbidden in (julie, tom, sam, b):
            await forbidden.call("incident.update", fail=True, **update)
        await manager.call("incident.update", fail=True, **dict(update, assignee_id=ids["Tom"]))
        await manager.call("incident.update", **update)
        await manager.call("incident.update", fail=True, **update)
        await sam.call("incident.update", **dict(update, version=2, status="Resolved"))
        assert (await a.call())["incidents"][0]["status"] == "Resolved"
        # Sam can hand off to a teammate, take the ticket back or assign the manager.
        for version, name in enumerate(["Kim", "Sam", "Max", "Sam"], start=3):
            await sam.call("incident.update", id=issue["id"], version=version,
                           assignee_id=ids[name], status="Resolved")
            assert (await manager.call())["incidents"][0]["assignee_id"] == ids[name]
        await sam.call("incident.update", fail=True, **dict(update,version=7,status="Resolved",assignee_id=ids["Tom"]))
        await tom.call("incident.update", fail=True, **dict(update,version=7,status="Resolved"))
        print("PASS member handoff, self-assignment, manager assignment and team boundaries")
        await a.call("incident.create", **ticket)
        await manager.call("incident.create", **ticket)
        print("PASS all roles reporting, cross-replica event, assignment boundaries, conflict, resolution")
        room = dict(kind="team", target=infra["id"])
        await sam.call("chat.send", **room, body="Infra only")
        await manager.notice("chat")
        assert (await manager.call("chat.history", **room))["messages"][0]["body"] == "Infra only"
        for forbidden in (a, b, tom):
            await forbidden.call("chat.history", fail=True, **room)
            await forbidden.call("chat.send", fail=True, **room, body="blocked")
        await tom.call("chat.send", kind="dm", target=ids["Max"], body="Across teams")
        await manager.notice("chat")
        assert (await manager.call("chat.history", kind="dm", target=ids["Tom"]))["messages"][0]["body"] == "Across teams"
        assert not (await sam.call("chat.history", kind="dm", target=ids["Tom"]))["messages"]
        await b.call("chat.send", fail=True, kind="dm", target=ids["Max"], body="blocked")
        await a.call("team.save", id=infra["id"], name="Infra", manager_id=ids["Julie"], member_ids=[ids["Tom"]])
        await sam.call("chat.history", fail=True, **room)
        await manager.call("chat.history", fail=True, **room)
        assert (await tom.call("chat.history", **room))["messages"]
        assert all(t["assignee_id"] is None for t in (await a.call())["incidents"])
        print("PASS private team history, cross-team DM, revoked access, roster changes")
        repo = dict(name="Service", url="https://github.com/example/service")
        await manager.call("repo.add", fail=True, **repo)
        await a.call("repo.add", fail=True, name="unsafe", url="javascript:alert(1)")
        await a.call("repo.add", **repo)
        again = await client("Tom")
        listing = await again.call()
        assert len({t["number"] for t in listing["incidents"]})==3
        assert len(listing["incidents"]) == 3 and listing["repos"][0]["name"] == "Service"
        other = await b.call()
        assert not other["incidents"] and not other["repos"] and not other["teams"] and len(other["people"])==1
        await a.call("repo.remove", id=listing["repos"][0]["id"])
        assert not (await sam.call())["repos"]
        await again.http.post("/api/auth/logout", json={})
        try:
            await again.call()
            raise AssertionError("revoked cookie still valid")
        except ConnectionClosed as exc:
            assert exc.rcvd.code == 4401
        print("PASS repository scope, reconnect persistence, session revocation")


if __name__ == "__main__":
    asyncio.run(main())
