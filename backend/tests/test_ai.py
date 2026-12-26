import io
import unittest
import zipfile
from unittest.mock import AsyncMock, patch

from assistant.graph import agent, proposal
from assistant.index import split_archive


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def test_bounded_source(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            for path in [
                "../secret.py",
                ".env.js",
                "node_modules/mod.js",
                "file.min.js",
                "secrets.json",
            ]:
                z.writestr("project/" + path, "not included")
            z.writestr("project/src/main.py", "print(42)")
        source = split_archive(archive.getvalue())
        self.assertEqual(source["files"], {"src/main.py": "print(42)"})

    def test_match_before_diff(self):
        source = {
            "files": {"main.py": "return 42\n"},
            "excerpts": [{"path": "main.py", "text": "return 42\n"}],
        }
        change = dict(path="main.py", before="return 42", after="return 43")
        self.assertIn("+return 43", proposal(source, change)["text"])
        source["files"]["main.py"] = "# first line\nreturn 42\n"
        self.assertEqual(proposal(source, change)["start"], 2)
        change["before"] = "return 123"
        self.assertEqual(proposal(source, change)["kind"], "snippet")

    async def test_automatic_workflow(self):
        source = {
            "files": {
                "list.js": "fetchProducts()",
                "api.js": "return products",
                "misc.md": "unrelated",
            },
            "excerpts": [dict(path="list.js", start=1, end=1, text="fetchProducts()")],
        }
        for prompt, intent, expected in [
            ("Why does this keep fetching?", "analysis", "analysis"),
            ("Fix it and explain why", "code", "code"),
            ("Which one should change?", "clarify", "clarify"),
            ("Explain only, no code", "code", "analysis"),
            ("", "code", "analysis"),
        ]:
            with self.subTest(prompt=prompt):
                answers = [
                    dict(
                        paths=["api.js", "list.js", "../outside"], symbols=["products"]
                    ),
                    dict(
                        mode=intent,
                        plan=["Check handler"],
                        explanation="check logs",
                        source_numbers=[1],
                        verification="refresh",
                    ),
                    dict(
                        path="api.js",
                        before="return products",
                        after="return products || []",
                    ),
                ]
                with (
                    patch(
                        "assistant.graph.retrieve", AsyncMock(return_value=source)
                    ) as retrieve,
                    patch(
                        "assistant.graph.infer", AsyncMock(side_effect=answers)
                    ) as model,
                ):
                    result = await agent.ainvoke(
                        dict(
                            scope="1:2",
                            project="demo/shop",
                            question=prompt,
                            attachments=["misc.md"],
                            incident={"title": "repeated requests"},
                            messages=[{"body": "implement a fix"}],
                        )
                    )
                    self.assertIn("repeated requests", retrieve.await_args.args[2])
                    self.assertIn("implement a fix", retrieve.await_args.args[2])
                    self.assertEqual(result["mode"], expected)
                    self.assertEqual(result["plan"], ["Check handler"])
                    self.assertEqual(
                        [c["path"] for c in result["source"]["excerpts"]],
                        ["api.js", "list.js", "misc.md"],
                    )
                    self.assertEqual(model.await_count, 3 if expected == "code" else 2)
                    if expected == "code":
                        self.assertEqual(result["proposal"]["kind"], "diff")
                    else:
                        self.assertNotIn("proposal", result)

    def test_read_long_files(self):
        from assistant.graph import read_files

        source = {
            "files": {"large.py": "# header\n" * 3000 + "target_call()"},
            "excerpts": [],
        }
        part = read_files(source, ["large.py", "../ignored"], ["target_call"])[
            "excerpts"
        ]
        self.assertEqual(len(part), 1)
        self.assertTrue(part[0]["partial"])
        self.assertIn("target_call", part[0]["text"])
        self.assertEqual(part[0]["end"], 3001)

    async def test_claude_contract(self):
        import os, json
        import httpx2 as httpx
        from fastapi import HTTPException
        from assistant.graph import diagnose, generate

        state = {
            "source": {
                "files": {"main.py": "return 42"},
                "excerpts": [dict(path="main.py", start=1, end=1, text="return 42")],
            },
            "question": "change return value",
            "mode": "code",
            "incident": None,
            "messages": [],
        }
        with patch.dict(os.environ, ANTHROPIC_API_KEY=""):
            with self.assertRaises(HTTPException) as missing:
                await diagnose(state)
            self.assertEqual(missing.exception.status_code, 503)
        responses = iter(
            [
                dict(
                    mode="code",
                    plan=["Update main.py"],
                    explanation="check return value",
                    source_numbers=[1],
                    verification="test the return",
                ),
                dict(path="main.py", before="return 42", after="return 43"),
                dict(path="main.py", before="return 42", after="return 44"),
            ]
        )

        async def respond(client, request, **kw):
            payload = json.loads(request.content)
            self.assertIn("output_config", payload)
            self.assertTrue(
                any("test-key" in v for v in request.headers.values()),
                list(request.headers),
            )
            self.assertNotIn("test-key", str(payload))
            body = next(responses)
            return httpx.Response(
                200,
                request=request,
                json={
                    "id": "msg_demo",
                    "type": "message",
                    "role": "assistant",
                    "model": payload["model"],
                    "content": [{"type": "text", "text": json.dumps(body)}],
                    "stop_reason": "max_tokens"
                    if body.get("after") == "return 44"
                    else "end_turn",
                    "usage": {"input_tokens": 10, "output_tokens": 10},
                },
            )

        with (
            patch.dict(
                os.environ,
                ANTHROPIC_API_KEY="test-key",
                ANTHROPIC_BASE_URL="http://127.0.0.1:1",
            ),
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", respond),
        ):
            state.update(await diagnose(state))
            self.assertIn("main.py", state["findings"]["evidence"])
            self.assertEqual((await generate(state))["proposal"]["kind"], "diff")
            with self.assertRaises(HTTPException):
                await generate(state)
