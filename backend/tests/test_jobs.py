import unittest

from assistant.jobs import fingerprint


class CacheTests(unittest.TestCase):
    def test_isolation_and_invalidation(self):
        user = {"company_id": 1, "id": 1}
        room = {"kind": "team", "target": 2}
        state = {
            "scope": "1:4",
            "project": "example/demo",
            "sha": "a" * 40,
            "question": "why",
            "history": [],
            "drafts": {},
            "incident": None,
            "messages": [],
            "attachments": [],
        }
        original = fingerprint(user, state, room)
        self.assertEqual(
            original, fingerprint(user, dict(reversed(list(state.items()))), room)
        )
        for name in state:
            self.assertNotEqual(
                original, fingerprint(user, {**state, name: "changed"}, room), name
            )
        self.assertNotEqual(original, fingerprint(user, state, dict(room, target=3)))
        for name in user:
            self.assertNotEqual(original, fingerprint({**user, name: 42}, state, room))


class SameTaskCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_repeat_requires_matching_context_and_valid_cache(self):
        from unittest.mock import AsyncMock, patch
        from api.studio import prepare_history

        user = {"company_id": 42, "id": 7}
        base = dict(
            scope="42:5",
            project="sample/demo",
            sha="123",
            question="Explain this",
            incident={"description": "Before"},
            messages=[{"body": "Before"}],
            attachments=["a.py"],
            drafts={},
        )
        data = dict(room={"kind": "team", "target": 1}, turns=[])
        marker = await prepare_history(user, data, dict(base))
        data["turns"].append(
            dict(
                question=base["question"],
                findings={"explanation": "test"},
                sources=[],
                decision="none",
                proposal=None,
                mode="analysis",
            )
        )
        with patch(
            "api.studio.redis.get",
            AsyncMock(return_value='{"findings":{"explanation":"test"}}'),
        ) as get:
            self.assertEqual(await prepare_history(user, data, dict(base)), marker)
            data["_last_request"] = marker
            for name, value in [
                ("incident", {"description": "After"}),
                ("messages", [{"body": "After"}]),
                ("attachments", []),
                ("sha", "other"),
                ("drafts", {"a.py": "change"}),
                ("question", "Why?"),
            ]:
                state = {**base, name: value}
                self.assertNotEqual(await prepare_history(user, data, state), marker)
                self.assertEqual(len(state["history"]), 1)
            get.return_value = None
            self.assertNotEqual(await prepare_history(user, data, dict(base)), marker)
            get.return_value = "{}"
            data["turns"][0]["decision"] = "rejected"
            self.assertNotEqual(await prepare_history(user, data, dict(base)), marker)
