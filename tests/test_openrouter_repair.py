import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.maintenance.openrouter_repair import OpenRouterRepairError, OpenRouterRepairService


class OpenRouterRepairServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "src" / "maintenance").mkdir(parents=True)
        (self.root / "src" / "maintenance" / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.calls = []
        self.output = {
            "issue_id": "test.sample",
            "title": "Correct sample value",
            "why": "The constant is incorrect.",
            "how": "Change the value to 2.",
            "critical_outcomes": ["The expected value is restored."],
            "affected_files": ["src/maintenance/sample.py"],
            "patch": "--- a/src/maintenance/sample.py\n+++ b/src/maintenance/sample.py\n@@ -1 +1 @@\n-VALUE = 1\n+VALUE = 2\n",
            "verification_steps": ["Run the focused tests."],
            "recovery_plan": "Restore the verified backup if checks fail.",
        }
        def provider_call(**kwargs):
            self.calls.append(kwargs)
            import json
            return json.dumps(self.output)
        self.service = OpenRouterRepairService(self.root, provider_call=provider_call)
        self.env = patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def preview(self):
        return self.service.create_preview(
            "owner-1", issue_summary="Fix sample constant",
            selected_files=["src/maintenance/sample.py"],
        )

    def test_preview_does_not_call_provider_or_return_source(self):
        preview = self.preview()
        self.assertEqual(self.calls, [])
        self.assertEqual(preview["files"][0]["path"], "src/maintenance/sample.py")
        self.assertNotIn("content", preview["files"][0])

    def test_generation_requires_explicit_consent(self):
        preview = self.preview()
        with self.assertRaises(OpenRouterRepairError):
            self.service.generate(
                "owner-1", preview_id=preview["preview_id"],
                sharing_digest=preview["sharing_digest"], share_with_provider=False,
            )
        self.assertEqual(self.calls, [])

    def test_wrong_owner_and_wrong_digest_are_rejected(self):
        preview = self.preview()
        with self.assertRaises(OpenRouterRepairError):
            self.service.generate(
                "owner-2", preview_id=preview["preview_id"],
                sharing_digest=preview["sharing_digest"], share_with_provider=True,
            )
        with self.assertRaises(OpenRouterRepairError):
            self.service.generate(
                "owner-1", preview_id=preview["preview_id"],
                sharing_digest="0" * 64, share_with_provider=True,
            )
        self.assertEqual(self.calls, [])

    def test_source_change_after_preview_invalidates_consent(self):
        preview = self.preview()
        (self.root / "src" / "maintenance" / "sample.py").write_text("VALUE = 9\n", encoding="utf-8")
        with self.assertRaises(OpenRouterRepairError):
            self.service.generate(
                "owner-1", preview_id=preview["preview_id"],
                sharing_digest=preview["sharing_digest"], share_with_provider=True,
            )
        self.assertEqual(self.calls, [])

    def test_valid_consent_sends_only_selected_source_and_returns_proposal(self):
        preview = self.preview()
        proposal = self.service.generate(
            "owner-1", preview_id=preview["preview_id"],
            sharing_digest=preview["sharing_digest"], share_with_provider=True,
        )
        self.assertEqual(proposal["issue_id"], "test.sample")
        self.assertEqual(list(self.calls[0]["files"]), ["src/maintenance/sample.py"])
        self.assertEqual(self.calls[0]["files"]["src/maintenance/sample.py"]["content"], "VALUE = 1\n")

    def test_authentication_and_security_sources_are_excluded(self):
        (self.root / "src" / "local_owner_auth.py").write_text("def verify():\\n    return True\\n", encoding="utf-8")
        with self.assertRaises(OpenRouterRepairError):
            self.service.create_preview(
                "owner-1", issue_summary="Review authentication",
                selected_files=["src/local_owner_auth.py"],
            )
        self.assertEqual(self.calls, [])

    def test_secret_like_source_is_rejected_before_preview(self):
        (self.root / "src" / "maintenance" / "sample.py").write_text('API_KEY = "super-secret-value-12345"\n', encoding="utf-8")
        with self.assertRaises(OpenRouterRepairError):
            self.preview()
        self.assertEqual(self.calls, [])

    def test_model_cannot_expand_selected_file_scope(self):
        preview = self.preview()
        self.output["affected_files"] = ["src/other.py"]
        with self.assertRaises(OpenRouterRepairError):
            self.service.generate(
                "owner-1", preview_id=preview["preview_id"],
                sharing_digest=preview["sharing_digest"], share_with_provider=True,
            )


if __name__ == "__main__":
    unittest.main()
