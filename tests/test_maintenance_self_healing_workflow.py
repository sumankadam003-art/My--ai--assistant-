import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.action_authorization import ApprovalStore
from src.maintenance.approval import MaintenanceApprovalService
from src.maintenance.openrouter_repair import OpenRouterRepairService
from src.maintenance.repair_engine import RepairEngine
from src.maintenance.repair_executor import RepairExecutor


class SelfHealingCodeRepairWorkflowTests(unittest.TestCase):
    """Exercise detect-target -> AI proposal -> owner approval -> apply -> verify."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.target = self.root / "src" / "sample.py"
        self.target.parent.mkdir(parents=True)
        self.target.write_text("VALUE = 1\\n", encoding="utf-8")
        self.output = {
            "issue_id": "test.sample",
            "title": "Correct sample value",
            "why": "The diagnostic identified the selected source file as needing repair.",
            "how": "Change the constant to the expected value.",
            "critical_outcomes": ["The source contains the expected value."],
            "affected_files": ["src/sample.py"],
            "patch": "--- a/src/sample.py\\n+++ b/src/sample.py\\n@@ -1 +1 @@\\n-VALUE = 1\\n+VALUE = 2\\n",
            "verification_steps": ["Compile the changed source and run regression tests."],
            "recovery_plan": "Restore the verified backup if verification fails.",
        }
        self.provider_calls = []
        def provider_call(**kwargs):
            self.provider_calls.append(kwargs)
            return json.dumps(self.output)
        self.ai = OpenRouterRepairService(self.root, provider_call=provider_call)
        self.engine = RepairEngine(self.root)
        self.approvals = MaintenanceApprovalService(ApprovalStore(ttl_seconds=120))
        self.executor = RepairExecutor(self.root)
        self.env = patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_full_owner_approved_repair_cycle_and_verification(self):
        # Preview is local-only and does not contact the AI provider.
        preview = self.ai.create_preview(
            "owner-1", issue_summary="Repair the detected sample source issue.",
            selected_files=["src/sample.py"],
            diagnostic_facts=["source.discovered.test: SOURCE_SYNTAX_ERROR"],
        )
        self.assertEqual(self.provider_calls, [])

        # Source is shared only after explicit owner consent to this exact preview.
        generated = self.ai.generate(
            "owner-1", preview_id=preview["preview_id"],
            sharing_digest=preview["sharing_digest"], share_with_provider=True,
        )
        self.assertEqual(len(self.provider_calls), 1)
        proposal = self.engine.prepare_proposal(**generated)

        # The exact patch, file scope and deterministic risk are approved.
        approval = self.approvals.request_approval(proposal.to_dict(), "owner-1")
        result = self.executor.execute(
            proposal,
            approval_service=self.approvals,
            approval_token=approval["approval_token"],
            owner_id="owner-1",
            verification_runner=lambda paths: {
                "success": self.target.read_text(encoding="utf-8") == "VALUE = 2\\n",
                "checked_files": list(paths),
            },
        )

        self.assertTrue(result["success"])
        self.assertEqual(result["status"], "APPLIED_VERIFIED")
        self.assertEqual(self.target.read_text(encoding="utf-8"), "VALUE = 2\\n")
        backup = self.root / ".neha_backups" / "maintenance" / result["backup_id"] / "src" / "sample.py"
        self.assertEqual(backup.read_text(encoding="utf-8"), "VALUE = 1\\n")

    def test_failed_verification_rolls_back_the_original_source(self):
        preview = self.ai.create_preview(
            "owner-1", issue_summary="Repair the detected sample source issue.",
            selected_files=["src/sample.py"],
        )
        generated = self.ai.generate(
            "owner-1", preview_id=preview["preview_id"],
            sharing_digest=preview["sharing_digest"], share_with_provider=True,
        )
        proposal = self.engine.prepare_proposal(**generated)
        approval = self.approvals.request_approval(proposal.to_dict(), "owner-1")
        from src.maintenance.repair_executor import RepairExecutionError
        with self.assertRaises(RepairExecutionError):
            self.executor.execute(
                proposal, approval_service=self.approvals,
                approval_token=approval["approval_token"], owner_id="owner-1",
                verification_runner=lambda paths: {"success": False},
            )
        self.assertEqual(self.target.read_text(encoding="utf-8"), "VALUE = 1\\n")


if __name__ == "__main__":
    unittest.main()
