"""Docker-only checks with synthetic accounts and a mocked email transport."""
import asyncio
import secrets
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from import_legacy import migrate
from api.auth.signup import passwords


class Registration(unittest.TestCase):
    def test_flow(self):
        suffix = secrets.token_hex(6)
        credentials = dict(email=f"owner{suffix}@example.com", password=secrets.token_urlsafe(12))
        body = dict(**credentials, company_name="Lab", name="Owner")
        with TestClient(app) as api, patch("api.auth.signup.send_code") as mail:
            self.assertEqual(api.post("/signup", json=body).status_code, 200)
            code = int(mail.call_args.args[1])
            self.assertEqual(api.post("/verify-otp", json=dict(body,otp=code)).status_code, 200)
            self.assertEqual(api.post("/login", json=credentials).status_code, 200)
            with api.websocket_connect("/ws", headers={"origin":"http://localhost:3000"}) as ws:
                self.assertEqual(ws.receive()["code"], 4401)
            with api.websocket_connect("/ws", headers={"origin":"https://elsewhere.example"}) as ws:
                self.assertEqual(ws.receive()["code"], 4403)
            password_hash = passwords.hash(credentials["password"])
            users = [dict(body, id=i, email=f"import{i}{suffix}@example.com", password=password_hash,role=role)
                     for i, role in enumerate(["Owner","Manager","Team Member"])]
            asyncio.run(migrate(dict(users=users, teams=[dict(team_name="Dev",manager_id=1,team_members=[2])])))
            result = api.post("/login", json=dict(credentials,email=users[2]["email"]))
            self.assertEqual(result.status_code, 200)
