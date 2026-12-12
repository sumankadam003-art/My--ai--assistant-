import tempfile
import unittest
from pathlib import Path

from src.maintenance.repair_engine import RepairEngine, RepairProposalError


class RepairEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.engine = RepairEngine(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def proposal_args(self):
        return {
            "issue_id": "diagnostic.python.sample",
            "title": "Correct sample value",
            "why": "The current value does not match the expected setting.",
            "how": "Change the constant from 1 to 2.",
            "critical_outcomes": ["Expected behavior is restored."],
            "affected_files": ["src/sample.py"],
            "patch": "--- a/src/sample.py\n+++ b/src/sample.py\n@@ -1 +1 @@\n-VALUE = 1\n+VALUE = 2\n",
            "verification_steps": ["Run the focused unit test.", "Run Python syntax validation."],
            "recovery_plan": "Restore the verified pre-change file if validation fails.",
            "risk_level": "low",
        }

    def test_prepares_proposal_without_modifying_file(self):
        before = (self.root / "src" / "sample.py").read_bytes()
        proposal = self.engine.prepare_proposal(**self.proposal_args())
        after = (self.root / "src" / "sample.py").read_bytes()

        self.assertEqual(before, after)
        self.assertEqual(proposal.affected_files, ("src/sample.py",))
        self.assertEqual(len(proposal.proposal_digest), 64)
        self.assertTrue(proposal.to_dict()["execution_enabled"])

    def test_caller_cannot_downgrade_automatically_assessed_critical_risk(self):
        target = self.root / "src" / "local_owner_auth.py"
        target.write_text("def verify():\n    return True\n", encoding="utf-8")
        args = self.proposal_args()
        args["affected_files"] = ["src/local_owner_auth.py"]
        args["patch"] = "--- a/src/local_owner_auth.py\n+++ b/src/local_owner_auth.py\n@@ -1,2 +1,2 @@\n def verify():\n-    return True\n+    return False\n"
        args["risk_level"] = "low"
        proposal = self.engine.prepare_proposal(**args)
        self.assertEqual(proposal.risk_level, "critical")

    def test_revalidation_detects_changed_source(self):
        proposal = self.engine.prepare_proposal(**self.proposal_args())
        (self.root / "src" / "sample.py").write_text("VALUE = 3\n", encoding="utf-8")

        result = self.engine.revalidate_proposal(proposal)

        self.assertFalse(result["valid"])
        self.assertEqual(result["status"], "STALE")
        self.assertEqual(result["changed_files"], ["src/sample.py"])

    def test_revalidation_accepts_unchanged_source(self):
        proposal = self.engine.prepare_proposal(**self.proposal_args())
        result = self.engine.revalidate_proposal(proposal)
        self.assertTrue(result["valid"])
        self.assertEqual(result["status"], "CURRENT")

    def test_rejects_path_traversal(self):
        args = self.proposal_args()
        args["affected_files"] = ["../outside.py"]
        args["patch"] = "--- a/../outside.py\n+++ b/../outside.py\n"
        with self.assertRaises(RepairProposalError):
            self.engine.prepare_proposal(**args)

    def test_rejects_patch_for_different_file(self):
        args = self.proposal_args()
        args["patch"] = "--- a/src/other.py\n+++ b/src/other.py\n"
        with self.assertRaises(RepairProposalError):
            self.engine.prepare_proposal(**args)

    def test_rejects_non_source_file(self):
        args = self.proposal_args()
        args["affected_files"] = ["secrets.env"]
        args["patch"] = "--- a/secrets.env\n+++ b/secrets.env\n"
        with self.assertRaises(RepairProposalError):
            self.engine.prepare_proposal(**args)

    def test_rejects_duplicate_paths(self):
        args = self.proposal_args()
        args["affected_files"] = ["src/sample.py", "src/sample.py"]
        with self.assertRaises(RepairProposalError):
            self.engine.prepare_proposal(**args)


if __name__ == "__main__":
    unittest.main()
