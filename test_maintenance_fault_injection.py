"""Isolated simultaneous fault-injection test for the Diagnostics engine.

All provider, dependency, and filesystem faults are mocked in-process.
No network calls, source edits, credential reads, or live service changes occur.
Run with: PYTHONPATH=src python -m unittest test_maintenance_fault_injection -v
"""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

import maintenance_diagnostics


class SimultaneousDiagnosticsFaultInjectionTests(unittest.TestCase):
    def test_five_faults_are_detected_in_one_isolated_run(self):
        original_is_file = Path.is_file
        original_find_spec = importlib.util.find_spec

        def simulated_is_file(path, *args, **kwargs):
            # Simulate exactly one missing core component; preserve all other
            # real repository-presence checks.
            if str(path).endswith("src/neha_gateway.py"):
                return False
            return original_is_file(path, *args, **kwargs)

        def simulated_find_spec(name, *args, **kwargs):
            # Simulate a missing dependency without uninstalling anything.
            if name == "httpx":
                return None
            return original_find_spec(name, *args, **kwargs)

        simulated_checks = (
            patch.object(
                maintenance_diagnostics.maintenance_health,
                "check_local_ai",
                return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."},
            ),
            patch.object(
                maintenance_diagnostics.maintenance_health,
                "check_gemini",
                return_value={"status": "OFFLINE", "detail": "SIMULATED: provider unavailable."},
            ),
            patch.object(
                maintenance_diagnostics.maintenance_health,
                "check_groq",
                return_value={"status": "AUTH_ERROR", "detail": "SIMULATED: authentication rejected."},
            ),
            patch.object(
                maintenance_diagnostics.maintenance_health,
                "check_cloud_memory",
                return_value={"status": "TIMEOUT", "detail": "SIMULATED: cloud memory timed out."},
            ),
            patch.object(Path, "is_file", autospec=True, side_effect=simulated_is_file),
            patch.object(importlib.util, "find_spec", side_effect=simulated_find_spec),
        )

        with simulated_checks[0], simulated_checks[1], simulated_checks[2], simulated_checks[3], simulated_checks[4], simulated_checks[5]:
            report = maintenance_diagnostics.run_diagnostics()

        expected = {
            "service.gemini": "OFFLINE",
            "service.groq": "AUTH_ERROR",
            "service.cloud_memory": "TIMEOUT",
            "dependency.httpx": "MISSING",
            "component.chat_gateway": "MISSING",
        }
        findings = {item["id"]: item for item in report["findings"]}

        for finding_id, expected_status in expected.items():
            with self.subTest(finding=finding_id):
                self.assertIn(finding_id, findings)
                self.assertEqual(findings[finding_id]["status"], expected_status)

        self.assertEqual(report["overall_status"], "ISSUES_FOUND")
        self.assertTrue(report["read_only"])
        self.assertFalse(report["inference_performed"])
        self.assertFalse(report["personal_data_accessed"])
        self.assertEqual(len(expected), 5)


if __name__ == "__main__":
    unittest.main()
