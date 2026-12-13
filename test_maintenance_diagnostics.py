import unittest
from unittest.mock import patch

import maintenance_diagnostics


class MaintenanceDiagnosticsTests(unittest.TestCase):
    def test_report_is_read_only_and_has_structured_findings(self):
        with (
            patch.object(maintenance_diagnostics.maintenance_health, "check_local_ai", return_value={"status": "OFFLINE", "detail": "Local endpoint unavailable."}),
            patch.object(maintenance_diagnostics.maintenance_health, "check_gemini", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(maintenance_diagnostics.maintenance_health, "check_groq", return_value={"status": "ONLINE", "detail": "Model list responded."}),
            patch.object(maintenance_diagnostics.maintenance_health, "check_cloud_memory", return_value={"status": "ONLINE", "detail": "Read-only query succeeded."}),
            patch("maintenance_health.test_provider_inference") as inference,
        ):
            report = maintenance_diagnostics.run_diagnostics()

        self.assertTrue(report["success"])
        self.assertTrue(report["read_only"])
        self.assertFalse(report["inference_performed"])
        self.assertFalse(report["personal_data_accessed"])
        self.assertEqual(report["overall_status"], "ISSUES_FOUND")
        self.assertTrue(any(item["id"] == "mobile.client" and item["status"] == "UNVERIFIED" for item in report["findings"]))
        self.assertTrue(any(item["id"] == "mobile.accessibility" and item["status"] == "UNVERIFIED" for item in report["findings"]))
        self.assertTrue(all({"id", "category", "status", "evidence", "probable_cause", "next_step"} <= set(item) for item in report["findings"]))
        inference.assert_not_called()

    def test_missing_component_is_reported_without_attempting_repair(self):
        with (
            patch.object(maintenance_diagnostics, "PROJECT_ROOT") as root,
            patch.object(maintenance_diagnostics.maintenance_health, "check_local_ai", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(maintenance_diagnostics.maintenance_health, "check_gemini", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(maintenance_diagnostics.maintenance_health, "check_groq", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(maintenance_diagnostics.maintenance_health, "check_cloud_memory", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
        ):
            root.__truediv__.return_value.is_file.return_value = False
            report = maintenance_diagnostics.run_diagnostics()

        missing = [item for item in report["findings"] if item["status"] == "MISSING"]
        self.assertGreater(len(missing), 0)
        self.assertTrue(all(item["next_step"].startswith("Review") for item in missing))

    def test_adapter_exception_is_sanitized(self):
        with (
            patch.object(maintenance_diagnostics.maintenance_health, "check_local_ai", side_effect=RuntimeError("secret-token")),
            patch.object(maintenance_diagnostics.maintenance_health, "check_gemini", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(maintenance_diagnostics.maintenance_health, "check_groq", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(maintenance_diagnostics.maintenance_health, "check_cloud_memory", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
        ):
            report = maintenance_diagnostics.run_diagnostics()

        item = next(item for item in report["findings"] if item["id"] == "service.local_ai")
        self.assertEqual(item["status"], "CHECK_ERROR")
        self.assertNotIn("secret-token", repr(report))


if __name__ == "__main__":
    unittest.main()
