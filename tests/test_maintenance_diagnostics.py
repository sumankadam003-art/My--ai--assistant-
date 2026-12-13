import subprocess
import unittest
from unittest.mock import patch

import maintenance_diagnostics as diagnostics


class AutomatedDiagnosticTests(unittest.TestCase):
    @patch("maintenance_diagnostics.subprocess.run")
    def test_curated_suite_pass_is_reported_without_raw_output(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=diagnostics.CURATED_TEST_COMMAND,
            returncode=0,
            stdout="Ran 5 tests in 0.01s\n\nOK",
            stderr="",
        )
        finding = diagnostics._automated_test_finding()
        self.assertEqual(finding["status"], "TESTS_PASSED")
        self.assertIn("5 tests", finding["evidence"])
        self.assertNotIn("OK", finding["evidence"])
        kwargs = run.call_args.kwargs
        self.assertEqual(kwargs["timeout"], diagnostics.TEST_TIMEOUT_SECONDS)
        self.assertEqual(kwargs["cwd"], str(diagnostics.PROJECT_ROOT))
        self.assertNotIn("GEMINI_API_KEY", kwargs["env"])

    @patch("maintenance_diagnostics.subprocess.run", side_effect=subprocess.TimeoutExpired("tests", 20))
    def test_timeout_is_reported_safely(self, _run):
        finding = diagnostics._automated_test_finding()
        self.assertEqual(finding["status"], "TEST_TIMEOUT")
        self.assertNotIn("stdout", finding["evidence"])

    @patch("maintenance_diagnostics.subprocess.run", side_effect=FileNotFoundError())
    def test_missing_runner_does_not_attempt_installation(self, _run):
        finding = diagnostics._automated_test_finding()
        self.assertEqual(finding["status"], "TEST_RUNNER_UNAVAILABLE")
        self.assertIn("no installation", finding["evidence"])

    @patch("maintenance_diagnostics.subprocess.run")
    def test_failed_suite_hides_detailed_output(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=diagnostics.CURATED_TEST_COMMAND,
            returncode=1,
            stdout="secret-like traceback\nRan 5 tests in 0.01s",
            stderr="",
        )
        finding = diagnostics._automated_test_finding()
        self.assertEqual(finding["status"], "TESTS_FAILED")
        self.assertNotIn("secret-like", finding["evidence"])


if __name__ == "__main__":
    unittest.main()
