import unittest

from maintenance.repair_planner import RepairPlanner, RepairPlanningError


def report(findings):
    return {
        "success": True,
        "read_only": True,
        "personal_data_accessed": False,
        "findings": findings,
    }


class RepairPlannerTests(unittest.TestCase):
    def setUp(self):
        self.planner = RepairPlanner()

    def test_healthy_findings_are_omitted(self):
        result = self.planner.plan(report([
            {"id": "runtime.python", "category": "Runtime", "status": "AVAILABLE"},
            {"id": "service.groq", "category": "Providers", "status": "ONLINE"},
        ]))
        self.assertEqual(result["items"], [])
        self.assertEqual(result["summary"]["repairable"], 0)
        self.assertTrue(result["read_only"])

    def test_passing_curated_tests_are_not_repair_items(self):
        result = self.planner.plan(report([
            {"id": "tests.repair_planner", "category": "Automated Tests", "status": "TESTS_PASSED"},
        ]))
        self.assertEqual(result["items"], [])
        self.assertEqual(result["summary"]["repairable"], 0)

    def test_known_status_gets_bounded_manual_instruction(self):
        result = self.planner.plan(report([
            {"id": "service.groq", "category": "Providers", "status": "AUTH_ERROR"},
        ]))
        item = result["items"][0]
        self.assertEqual(item["action"], "MANUAL_INTERVENTION_REQUIRED")
        self.assertFalse(item["repair_proposal_created"])
        self.assertIn("privately", item["instruction"])

    def test_unknown_status_fails_closed_to_manual_review(self):
        result = self.planner.plan(report([
            {"id": "unknown", "category": "Unknown", "status": "NEW_STATUS"},
        ]))
        self.assertEqual(result["items"][0]["action"], "MANUAL_INTERVENTION_REQUIRED")
        self.assertFalse(result["patches_generated"])

    def test_rejects_report_that_is_not_read_only(self):
        with self.assertRaises(RepairPlanningError):
            self.planner.plan({
                "success": True, "read_only": False,
                "personal_data_accessed": False, "findings": [],
            })

    def test_rejects_malformed_finding(self):
        with self.assertRaises(RepairPlanningError):
            self.planner.plan(report([{"status": "OFFLINE"}]))


if __name__ == "__main__":
    unittest.main()
