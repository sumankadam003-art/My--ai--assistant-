import subprocess
import unittest
from unittest.mock import patch

import maintenance_diagnostics as diagnostics


class AutomatedDiagnosticTests(unittest.TestCase):
    def test_source_validation_compiles_allowlisted_file_without_writing(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sample.py"
            source.write_text("VALUE = 1\n", encoding="utf-8")
            with patch.object(diagnostics, "PROJECT_ROOT", root), patch.dict(
                diagnostics.SOURCE_VALIDATION_PATHS, {"sample": "sample.py"}, clear=True
            ):
                findings = diagnostics._source_validation_findings()
            self.assertEqual(findings[0]["status"], "SOURCE_VALID")
            self.assertFalse((root / "__pycache__").exists())

    def test_source_validation_discovers_unlisted_python_modules(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "src" / "new_feature" / "module.py"
            source.parent.mkdir(parents=True)
            source.write_text("def broken(:\\n", encoding="utf-8")
            with patch.object(diagnostics, "PROJECT_ROOT", root), patch.dict(
                diagnostics.SOURCE_VALIDATION_PATHS, {}, clear=True
            ):
                findings = diagnostics._source_validation_findings()
            discovered = [item for item in findings if item.get("source_path") == "src/new_feature/module.py"]
            self.assertEqual(len(discovered), 1)
            self.assertTrue(discovered[0]["id"].startswith("source.discovered."))
            self.assertEqual(discovered[0]["status"], "SOURCE_SYNTAX_ERROR")
            self.assertNotIn("def broken", discovered[0]["evidence"])

    def test_source_validation_reports_syntax_error_without_source_text(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "broken.py").write_text("def broken(:\n", encoding="utf-8")
            with patch.object(diagnostics, "PROJECT_ROOT", root), patch.dict(
                diagnostics.SOURCE_VALIDATION_PATHS, {"broken": "broken.py"}, clear=True
            ):
                findings = diagnostics._source_validation_findings()
            self.assertEqual(findings[0]["status"], "SOURCE_SYNTAX_ERROR")
            self.assertNotIn("def broken", findings[0]["evidence"])

    def test_test_command_is_curated_and_time_bounded(self):
        self.assertLessEqual(diagnostics.TEST_TIMEOUT_SECONDS, 30)
        self.assertIn("tests.test_maintenance_repair_executor", diagnostics.CURATED_TEST_MODULES)
        self.assertNotIn("pytest", diagnostics.CURATED_TEST_COMMAND)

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

    @patch("maintenance_diagnostics.subprocess.run")
    def test_failed_tests_return_only_safe_production_source_paths(self, run):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "src" / "service.py"
            source.parent.mkdir(parents=True)
            source.write_text("VALUE = 1\\n", encoding="utf-8")
            protected = root / "src" / "local_owner_auth.py"
            protected.write_text("VALUE = 1\\n", encoding="utf-8")
            output = (
                f'File "{source}", line 1, in run\\n'
                f'File "{protected}", line 1, in verify\\n'
                "Ran 2 tests in 0.01s\\n"
            )
            run.return_value = subprocess.CompletedProcess(
                args=diagnostics.CURATED_TEST_COMMAND, returncode=1,
                stdout=output, stderr="private assertion text",
            )
            with patch.object(diagnostics, "PROJECT_ROOT", root):
                finding = diagnostics._automated_test_finding()
        self.assertEqual(finding["status"], "TESTS_FAILED")
        self.assertEqual(finding["source_paths"], ["src/service.py"])
        self.assertNotIn("private assertion text", str(finding))

    def test_mobile_handshake_reports_connectivity_without_claiming_accessibility(self):
        client = {"platform": "android", "app_version": "1.0.0"}
        with (
            patch.object(diagnostics, "_runtime_findings", return_value=[]),
            patch.object(diagnostics, "_component_findings", return_value=[]),
            patch.object(diagnostics, "_source_validation_findings", return_value=[]),
            patch.object(diagnostics, "_automated_test_finding", return_value=diagnostics._finding(
                "tests.curated", "Automated Tests", "TESTS_PASSED", "Passed.", "None.", "No action required."
            )),
            patch.object(diagnostics.maintenance_health, "check_local_ai", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(diagnostics.maintenance_health, "check_gemini", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(diagnostics.maintenance_health, "check_groq", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
            patch.object(diagnostics.maintenance_health, "check_cloud_memory", return_value={"status": "NOT_CONFIGURED", "detail": "Not configured."}),
        ):
            report = diagnostics.run_diagnostics(mobile_client=client)
        mobile = {item["id"]: item for item in report["findings"] if item["id"].startswith("mobile.")}
        self.assertEqual(mobile["mobile.client"]["status"], "CLIENT_CONNECTED")
        self.assertEqual(mobile["mobile.client"]["severity"], "info")
        self.assertEqual(mobile["mobile.accessibility"]["status"], "UNVERIFIED")
        self.assertIn("android", mobile["mobile.client"]["evidence"])


if __name__ == "__main__":
    unittest.main()
