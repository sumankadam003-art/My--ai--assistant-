import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import maintenance_health


class MaintenanceHealthTests(unittest.TestCase):
    def test_provider_check_reports_unconfigured_without_network(self):
        with patch.object(maintenance_health, "_read_provider_keys", return_value={}):
            with patch.object(maintenance_health.httpx, "get") as request:
                result = maintenance_health.check_gemini()
        self.assertEqual(result["status"], "NOT_CONFIGURED")
        request.assert_not_called()

    def test_gemini_check_uses_key_without_returning_it(self):
        with tempfile.TemporaryDirectory() as directory:
            key_file = Path(directory) / ".env"
            key_file.write_text("GEMINI_API_KEY=private-test-key\n", encoding="utf-8")
            response = Mock(status_code=200)
            with (
                patch.object(maintenance_health, "KEY_FILE", key_file),
                patch.object(maintenance_health.httpx, "get", return_value=response) as request,
            ):
                result = maintenance_health.check_gemini()
        self.assertEqual(result["status"], "ONLINE")
        self.assertNotIn("private-test-key", repr(result))
        self.assertEqual(request.call_args.kwargs["headers"], {"x-goog-api-key": "private-test-key"})

    def test_provider_auth_error_is_distinguished(self):
        with patch.object(maintenance_health, "_read_provider_keys", return_value={"GROQ_API_KEY": "secret"}):
            with patch.object(maintenance_health.httpx, "get", return_value=Mock(status_code=401)):
                result = maintenance_health.check_groq()
        self.assertEqual(result["status"], "AUTH_ERROR")
        self.assertNotIn("secret", repr(result))

    def test_cloud_memory_not_configured_does_not_make_request(self):
        with patch.object(maintenance_health.cloud_memory, "is_configured", return_value=False):
            with patch.object(maintenance_health.httpx, "get") as request:
                result = maintenance_health.check_cloud_memory()
        self.assertEqual(result["status"], "NOT_CONFIGURED")
        request.assert_not_called()

    def test_cloud_memory_success_is_read_only_get(self):
        with (
            patch.object(maintenance_health.cloud_memory, "is_configured", return_value=True),
            patch.object(maintenance_health.cloud_memory, "NEHA_CLOUD_OWNER_ID", "owner-1"),
            patch.object(maintenance_health.cloud_memory, "SUPABASE_URL", "https://example.invalid"),
            patch.object(maintenance_health.cloud_memory, "_headers", return_value={"Authorization": "Bearer secret"}),
            patch.object(maintenance_health.httpx, "get", return_value=Mock(status_code=200)) as request,
        ):
            result = maintenance_health.check_cloud_memory()
        self.assertEqual(result["status"], "ONLINE")
        self.assertEqual(request.call_args.args[0], "https://example.invalid/rest/v1/neha_memories")
        self.assertEqual(request.call_args.kwargs["params"], {"select": "id", "user_id": "eq.owner-1", "limit": "1"})
        self.assertNotIn("secret", repr(result))

    def test_provider_inference_uses_fixed_prompt_without_history(self):
        with patch("gemini_brain.ask_gemini", return_value="NEHA HEALTH CHECK OK") as ask:
            result = maintenance_health.test_provider_inference("gemini")
        self.assertEqual(result["status"], "ONLINE")
        ask.assert_called_once_with("Reply with exactly: NEHA HEALTH CHECK OK", [])

    def test_provider_inference_failure_does_not_expose_provider_error(self):
        with patch("groq_brain.ask_groq", side_effect=RuntimeError("private credential detail")) as ask:
            result = maintenance_health.test_provider_inference("groq")
        self.assertEqual(result["status"], "FAILED")
        self.assertNotIn("private credential detail", repr(result))
        ask.assert_called_once()

    def test_provider_inference_rejects_unknown_provider(self):
        result = maintenance_health.test_provider_inference("openai")
        self.assertEqual(result["status"], "INVALID_PROVIDER")

    def test_local_ai_reports_not_configured_without_health_address(self):
        with patch.object(maintenance_health, "LOCAL_AI_HEALTH_URL", ""):
            with patch.object(maintenance_health.urllib.request, "urlopen") as request:
                result = maintenance_health.check_local_ai()
        self.assertEqual(result["status"], "NOT_CONFIGURED")
        request.assert_not_called()

    def test_local_ai_reports_offline_when_configured_health_endpoint_is_unreachable(self):
        with (
            patch.object(maintenance_health, "LOCAL_AI_HEALTH_URL", "http://127.0.0.1:8080/health"),
            patch.object(maintenance_health.urllib.request, "urlopen", side_effect=OSError("offline")),
        ):
            result = maintenance_health.check_local_ai()
        self.assertEqual(result["status"], "OFFLINE")

    def test_device_metrics_are_structured_or_explicitly_unavailable(self):
        self.assertIn(maintenance_health._read_memory()["status"], {"AVAILABLE", "UNAVAILABLE"})
        self.assertIn(maintenance_health._read_storage()["status"], {"AVAILABLE", "UNAVAILABLE"})
        self.assertIn(maintenance_health._read_cpu()["status"], {"AVAILABLE", "UNAVAILABLE"})

    def test_health_payload_is_read_only_and_contains_expected_categories(self):
        with (
            patch.object(maintenance_health, "check_cloud_memory", return_value={"status": "ONLINE", "detail": "ok"}),
            patch.object(maintenance_health, "check_gemini", return_value={"status": "ONLINE", "detail": "ok"}),
            patch.object(maintenance_health, "check_groq", return_value={"status": "OFFLINE", "detail": "offline"}),
            patch.object(maintenance_health, "check_local_ai", return_value={"status": "OFFLINE", "detail": "offline"}),
            patch.object(maintenance_health, "_read_cpu", return_value={"status": "AVAILABLE", "detail": {"used_percent": 5}}),
            patch.object(maintenance_health, "_read_memory", return_value={"status": "AVAILABLE", "detail": {"used_percent": 20}}),
            patch.object(maintenance_health, "_read_storage", return_value={"status": "AVAILABLE", "detail": {"used_percent": 30}}),
        ):
            payload = maintenance_health.collect_system_health()
        self.assertTrue(payload["read_only"])
        self.assertEqual(set(payload["services"]), {
            "backend", "api", "cloud_memory", "gemini", "groq", "local_ai", "mobile",
        })
        self.assertEqual(set(payload["device"]), {"cpu", "memory", "storage"})


if __name__ == "__main__":
    unittest.main()
