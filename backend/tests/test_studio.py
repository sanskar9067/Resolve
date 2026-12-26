import unittest

from fastapi import HTTPException

from api.studio import Command, apply_change, diff
from assistant.graph import diagnose


class StudioTests(unittest.IsolatedAsyncioTestCase):
    def test_review_and_revert(self):
        files = {"page.js": "const x = 1;\n"}
        changed = "const x = 2;\n"
        turn = {
            "decision": "pending",
            "proposal": {"path": "page.js", "_updated": changed},
        }
        data = {"drafts": {}, "turns": [turn]}
        apply_change(data, Command(action="accept", repo_id=1), files)
        self.assertEqual(data["drafts"]["page.js"], changed)
        self.assertIn("+const x = 2;", diff("page.js", files["page.js"], changed))
        with self.assertRaises(HTTPException):
            apply_change(data, Command(action="accept", repo_id=1), files)
        apply_change(
            data,
            Command(action="save", repo_id=1, path="page.js", text=files["page.js"]),
            files,
        )
        self.assertEqual(data["drafts"], {})

    def test_reject_keeps_earlier_draft(self):
        data = {
            "drafts": {"page.js": "saved"},
            "turns": [
                {
                    "decision": "pending",
                    "proposal": {"path": "page.js", "_updated": "new"},
                }
            ],
        }
        apply_change(data, Command(action="reject", repo_id=1), {"page.js": "original"})
        self.assertEqual(data["drafts"]["page.js"], "saved")
        self.assertNotIn("_updated", data["turns"][0]["proposal"])

    async def test_followup_uses_edited_line(self):
        result = await diagnose(
            {
                "question": "What was added at line 1 of src/app/page.js?",
                "mode": "analysis",
                "drafts": {"src/app/page.js": "// marker"},
                "source": {"files": {"src/app/page.js": "// marker\nold code"}},
            }
        )
        self.assertIn("// marker", result["findings"]["explanation"])
        self.assertNotIn("proposal", result)
