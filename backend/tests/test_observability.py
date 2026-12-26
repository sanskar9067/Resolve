import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from assistant import observability as obs
from assistant import worker
from assistant.graph import MODEL
from langsmith import Client

ENV = {
    "LANGSMITH_TRACING": "true",
    "LANGSMITH_API_KEY": "test-key",
    "LANGSMITH_PROJECT": "resolve-smoke",
    "LANGSMITH_ENDPOINT": "http://127.0.0.1:1",
}


class Traces(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        obs.client.cache_clear()
        self.addCleanup(obs.client.cache_clear)
        # Exercise real RunTree serialization with a synchronous, mocked transport.
        fake = Client(
            api_url="http://127.0.0.1:1", api_key="test-key", auto_batch_tracing=False
        )
        self.enterContext(patch.object(obs, "Client", return_value=fake))
        self.addCleanup(fake.close)

    def test_disabled_or_missing_key(self):
        for flag, key in [("false", "test"), ("true", "")]:
            with (
                patch.dict(os.environ, LANGSMITH_TRACING=flag, LANGSMITH_API_KEY=key),
                patch.object(obs, "client") as make,
            ):
                with obs.trace_job("123", {}):
                    pass
                make.assert_not_called()

    async def test_real_graph_metadata_only(self):
        private = "PRIVATE_SENTINEL"
        state = {
            "scope": "1:3",
            "project": private,
            "question": "Fix " + private,
            "incident": {"title": private},
            "messages": [{"body": private}],
            "drafts": {"a.py": private},
            "attachments": ["a.py"],
        }
        source = {
            "files": {"a.py": private},
            "excerpts": [{"path": "a.py", "text": private, "start": 1, "end": 1}],
        }
        answers = iter(
            [
                dict(paths=["a.py"], symbols=[]),
                dict(
                    mode="code",
                    plan=[private],
                    explanation=private,
                    verification=private,
                    source_numbers=[1],
                ),
                dict(path="a.py", before=private, after="return 42"),
            ]
        )

        async def fake(state, schema, instructions):
            with obs.model_call(MODEL, schema.__name__) as metrics:
                metrics["usage_metadata"] = {
                    "input_tokens": 10,
                    "output_tokens": 4,
                    "total_tokens": 14,
                }
                return next(answers)

        with (
            patch.dict(os.environ, ENV),
            patch.object(Client, "create_run") as post,
            patch("assistant.graph.retrieve", AsyncMock(return_value=source)),
            patch("assistant.graph.infer", fake),
            patch.object(worker, "stage", AsyncMock()),
        ):
            result = json.loads(await worker.generate(None, "abc123", state, 2))
            self.assertEqual(result["proposal"]["kind"], "diff")
            calls = [c.kwargs for c in post.call_args_list]
            self.assertNotIn(private, str(post.call_args_list))
            self.assertNotIn("test-key", str(post.call_args_list))
            self.assertEqual(len(calls), 8)
            root = calls[0]
            self.assertEqual(root["name"], "Resolve agent")
            self.assertEqual(root["extra"]["metadata"]["attempt"], 2)
            self.assertEqual(root["outputs"]["route"], "code")
            self.assertEqual(root["outputs"]["proposal"], "diff")
            self.assertEqual({r["trace_id"] for r in calls}, {root["id"]})
            self.assertEqual(
                [r["name"] for r in calls[1:] if r["run_type"] != "llm"],
                ["search", "read", "analyze_and_plan", "generate"],
            )
            self.assertTrue(all(r["end_time"] for r in calls))
            self.assertEqual(calls[-1]["outputs"]["usage_metadata"]["total_tokens"], 14)

    def test_cancellation_and_errors_are_sanitized(self):
        with patch.dict(os.environ, ENV), patch.object(Client, "create_run") as post:
            for exc in [ValueError("PRIVATE_SENTINEL"), asyncio.CancelledError()]:
                with self.assertRaises(type(exc)), obs.trace_job("abc123", {}):
                    raise exc
                self.assertTrue(post.call_args.kwargs["error"])
                self.assertNotIn("PRIVATE_SENTINEL", str(post.call_args))
            with obs.trace_job("abc123", {}, attempt=0, cached=True):
                pass
            self.assertTrue(post.call_args.kwargs["extra"]["metadata"]["cache_hit"])

    def test_export_failure_does_not_break_job(self):
        with (
            patch.dict(os.environ, ENV),
            patch.object(
                Client, "create_run", side_effect=RuntimeError("PRIVATE_SENTINEL")
            ),
            self.assertLogs(obs.log) as logs,
        ):
            with obs.trace_job("abc", {}) as summary:
                summary["route"] = "analysis"
        self.assertNotIn("PRIVATE_SENTINEL", str(logs.output))
