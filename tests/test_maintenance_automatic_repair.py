import unittest

from maintenance.automatic_repair import (
    AutomaticRepairPlanner,
    AutomaticRepairPlanningError,
)


def report(findings):
    return {
        "success": True,
        "read_only": True,
        "personal_data_accessed": False,
        "findings": findings,
    }


class AutomaticRepairPlannerTests(unittest.TestCase):
    def setUp(self):
        self.planner = AutomaticRepairPlanner()

    def test_known_syntax_finding_maps_to_exact_safe_path(self):
        result = self.planner.plan(report([{
            "id": "source.chat_gateway",
            "status": "SOURCE_SYNTAX_ERROR",
        }]))
        self.assertEqual(result["candidate_files"], ["src/neha_gateway.py"])
        self.assertEqual(result["items"][0]["state"], "AI_REPAIR_CANDIDATE")
        self.assertFalse(result["source_shared"])
        self.assertFalse(result["automatic_execution"])

    def test_discovered_source_syntax_error_becomes_bounded_candidate(self):
        result = self.planner.plan(report([{
            "id": "source.discovered.0123456789abcdef",
            "status": "SOURCE_SYNTAX_ERROR",
            "source_path": "src/new_feature/module.py",
        }]))
        self.assertEqual(result["candidate_files"], ["src/new_feature/module.py"])
        self.assertEqual(result["items"][0]["state"], "AI_REPAIR_CANDIDATE")

    def test_discovered_source_path_cannot_escape_or_target_protected_code(self):
        for path in (
            "../../outside.py",
            "src/authentication.py",
            "src/security/guard.py",
            "tests/.env.py",
            "neha-mobile/src/app.tsx",
        ):
            with self.subTest(path=path):
                result = self.planner.plan(report([{
                    "id": "source.discovered.0123456789abcdef",
                    "status": "SOURCE_SYNTAX_ERROR",
                    "source_path": path,
                }]))
                self.assertEqual(result["candidate_files"], [])
                self.assertEqual(result["items"][0]["state"], "MANUAL_REVIEW_REQUIRED")

    def test_failed_test_source_frames_become_repair_candidates(self):
        result = self.planner.plan(report([{
            "id": "tests.repair_planner",
            "status": "TESTS_FAILED",
            "source_paths": ["src/request_orchestrator.py", "src/local_owner_auth.py"],
        }]))
        self.assertEqual(result["candidate_files"], ["src/request_orchestrator.py"])
        self.assertEqual(result["items"][0]["state"], "AI_REPAIR_CANDIDATE")

    def test_healthy_findings_are_omitted(self):
        result = self.planner.plan(report([
            {"id": "runtime.python", "status": "AVAILABLE"},
            {"id": "tests.repair_planner", "status": "TESTS_PASSED"},
        ]))
        self.assertEqual(result["items"], [])
        self.assertEqual(result["candidate_files"], [])

    def test_auth_and_protected_findings_never_become_candidates(self):
        result = self.planner.plan(report([
            {"id": "source.maintenance_api", "status": "SOURCE_SYNTAX_ERROR"},
            {"id": "component.maintenance_auth", "status": "MISSING"},
            {"id": "service.groq", "status": "AUTH_ERROR"},
        ]))
        self.assertEqual(result["candidate_files"], [])
        self.assertTrue(all(item["state"] == "MANUAL_REVIEW_REQUIRED" for item in result["items"]))

    def test_untrusted_finding_fields_cannot_choose_a_path(self):
        result = self.planner.plan(report([{
            "id": "source.chat_gateway",
            "status": "SOURCE_SYNTAX_ERROR",
            "source_path": "src/maintenance_session.py",
            "path": "../../.env",
        }]))
        self.assertEqual(result["candidate_files"], ["src/neha_gateway.py"])

    def test_only_registered_repair_statuses_are_candidates(self):
        result = self.planner.plan(report([{
            "id": "source.chat_gateway",
            "status": "AVAILABLE",
        }]))
        self.assertEqual(result["candidate_files"], [])

    def test_duplicate_findings_do_not_duplicate_paths(self):
        result = self.planner.plan(report([
            {"id": "source.chat_gateway", "status": "SOURCE_SYNTAX_ERROR"},
            {"id": "source.chat_gateway", "status": "SOURCE_UNREADABLE"},
        ]))
        self.assertEqual(result["candidate_files"], ["src/neha_gateway.py"])

    def test_rejects_non_read_only_or_private_report(self):
        bad = report([])
        bad["personal_data_accessed"] = True
        with self.assertRaises(AutomaticRepairPlanningError):
            self.planner.plan(bad)

    def test_rejects_unknown_or_malformed_report(self):
        with self.assertRaises(AutomaticRepairPlanningError):
            self.planner.plan({"success": False})


if __name__ == "__main__":
    unittest.main()
