import hashlib
import tempfile
import unittest
from pathlib import Path

from src.action_authorization import ApprovalStore
from src.maintenance.approval import MaintenanceApprovalService
from src.maintenance.repair_engine import RepairEngine
from src.maintenance.repair_executor import RepairExecutionError, RepairExecutor


class RepairExecutorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "src").mkdir()
        self.target = self.root / "src" / "sample.py"
        self.original = b"value = 1\n"
        self.target.write_bytes(self.original)
        self.patch = (
            "--- a/src/sample.py\n"
            "+++ b/src/sample.py\n"
            "@@ -1 +1 @@\n"
            "-value = 1\n"
            "+value = 2\n"
        )
        self.engine = RepairEngine(self.root)
        self.proposal = self.engine.prepare_proposal(
            issue_id="test.issue", title="Update sample value",
            why="The sample value is incorrect.",
            how="Replace the exact existing line.",
            critical_outcomes=["The expected value is present."],
            affected_files=["src/sample.py"], patch=self.patch,
            verification_steps=["Confirm the updated source compiles."],
            recovery_plan="Restore the verified backup if verification fails.",
            risk_level="low",
        )
        self.approvals = MaintenanceApprovalService(ApprovalStore())
        self.executor = RepairExecutor(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def _approval(self):
        issued = self.approvals.request_approval(self.proposal, "owner-1")
        return issued["approval_token"]

    def test_applies_only_after_approval_and_creates_verified_backup(self):
        token = self._approval()
        result = self.executor.execute(
            self.proposal, approval_service=self.approvals,
            approval_token=token, owner_id="owner-1",
            verification_runner=lambda paths: {"success": True, "checked_files": list(paths)},
        )
        self.assertTrue(result["success"])
        self.assertEqual(self.target.read_bytes(), b"value = 2\n")
        backup = self.root / ".neha_backups" / "maintenance" / result["backup_id"] / "src" / "sample.py"
        self.assertEqual(backup.read_bytes(), self.original)
        self.assertEqual(hashlib.sha256(backup.read_bytes()).hexdigest(), hashlib.sha256(self.original).hexdigest())

    def test_failed_verification_rolls_back_original_file(self):
        token = self._approval()
        with self.assertRaises(RepairExecutionError):
            self.executor.execute(
                self.proposal, approval_service=self.approvals,
                approval_token=token, owner_id="owner-1",
                verification_runner=lambda paths: {"success": False},
            )
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_stale_source_is_not_modified(self):
        self.target.write_bytes(b"value = 9\n")
        token = self._approval()
        with self.assertRaises(RepairExecutionError):
            self.executor.execute(
                self.proposal, approval_service=self.approvals,
                approval_token=token, owner_id="owner-1",
                verification_runner=lambda paths: {"success": True},
            )
        self.assertEqual(self.target.read_bytes(), b"value = 9\n")

    def test_wrong_owner_cannot_execute(self):
        token = self._approval()
        with self.assertRaises(RepairExecutionError):
            self.executor.execute(
                self.proposal, approval_service=self.approvals,
                approval_token=token, owner_id="owner-2",
                verification_runner=lambda paths: {"success": True},
            )
        self.assertEqual(self.target.read_bytes(), self.original)


if __name__ == "__main__":
    unittest.main()
