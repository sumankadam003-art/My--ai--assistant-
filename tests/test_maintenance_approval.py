import unittest

from src.action_authorization import ApprovalStore
from src.maintenance.approval import MaintenanceApprovalError, MaintenanceApprovalService
from src.maintenance.risk_assessment import assess_repair_risk


class MaintenanceRiskTests(unittest.TestCase):
    def test_single_isolated_file_is_low(self):
        self.assertEqual(assess_repair_risk(["src/helpers/formatting.py"], "--- a/src/helpers/formatting.py\n+++ b/src/helpers/formatting.py\n")[0], "low")

    def test_multiple_files_are_medium(self):
        self.assertEqual(assess_repair_risk(["src/a.py", "src/b.py"], "small patch")[0], "medium")

    def test_core_execution_is_high(self):
        self.assertEqual(assess_repair_risk(["src/control_plane/execution.py"], "small patch")[0], "high")

    def test_authentication_is_critical(self):
        self.assertEqual(assess_repair_risk(["src/local_owner_auth.py"], "small patch")[0], "critical")


class MaintenanceApprovalTests(unittest.TestCase):
    def setUp(self):
        self.service = MaintenanceApprovalService(ApprovalStore(ttl_seconds=120))
        self.proposal = {
            "proposal_id": "proposal-123",
            "proposal_digest": "a" * 64,
            "title": "Repair sample",
            "why": "A test condition is failing.",
            "how": "Update one isolated source line.",
            "affected_files": ["src/helpers/formatting.py"],
            "risk_level": "low",
            "critical_outcomes": ["Expected behavior returns."],
            "verification_steps": ["Run focused tests."],
            "recovery_plan": "Restore the verified original file.",
        }

    def test_review_shows_risk_and_execution_disabled(self):
        review = self.service.review_payload(self.proposal)
        self.assertEqual(review["risk_label"], "LOW")
        self.assertFalse(review["execution_enabled"])
        self.assertTrue(review["approval_required"])

    def test_low_risk_requires_explicit_approval_and_is_single_use(self):
        issued = self.service.request_approval(self.proposal, "owner-1")
        self.assertTrue(self.service.consume_approval(issued["approval_token"], self.proposal, "owner-1"))
        self.assertFalse(self.service.consume_approval(issued["approval_token"], self.proposal, "owner-1"))

    def test_high_risk_requires_typed_confirmation(self):
        self.proposal["risk_level"] = "high"
        with self.assertRaises(MaintenanceApprovalError):
            self.service.request_approval(self.proposal, "owner-1")
        issued = self.service.request_approval(self.proposal, "owner-1", "APPROVE HIGH RISK")
        self.assertTrue(issued["success"])

    def test_critical_risk_requires_separate_typed_confirmation(self):
        self.proposal["risk_level"] = "critical"
        with self.assertRaises(MaintenanceApprovalError):
            self.service.request_approval(self.proposal, "owner-1", "APPROVE HIGH RISK")
        issued = self.service.request_approval(self.proposal, "owner-1", "APPROVE CRITICAL RISK")
        self.assertTrue(issued["success"])

    def test_receipt_is_bound_to_exact_proposal(self):
        issued = self.service.request_approval(self.proposal, "owner-1")
        changed = dict(self.proposal, proposal_digest="b" * 64)
        self.assertFalse(self.service.consume_approval(issued["approval_token"], changed, "owner-1"))

    def test_receipt_is_bound_to_owner(self):
        issued = self.service.request_approval(self.proposal, "owner-1")
        self.assertFalse(self.service.consume_approval(issued["approval_token"], self.proposal, "owner-2"))


if __name__ == "__main__":
    unittest.main()
