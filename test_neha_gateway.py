import unittest
from unittest.mock import patch

from src.neha_gateway import NehaGateway


class NehaGatewayPrivacyTests(unittest.TestCase):
    def test_external_provider_receives_explicit_history_but_no_saved_memory(self):
        seen = {}

        def provider(prompt, history):
            seen["prompt"] = prompt
            seen["history"] = history
            return "Answer"

        gateway = NehaGateway()
        gateway.providers = [("fake", provider)]
        with patch("src.neha_gateway.is_cloud_memory_configured", return_value=False):
            reply = gateway.ask(
                "What is astronomy?",
                history=[{"role": "user", "content": "PRIVATE_OLD_CONVERSATION"}],
                user_id="owner-1",
            )

        self.assertEqual(reply, "Answer")
        self.assertIn("What is astronomy?", seen["prompt"])
        self.assertNotIn("PRIVATE_OLD_CONVERSATION", seen["prompt"])
        self.assertNotIn("RELEVANT SAVED MEMORIES", seen["prompt"])
        self.assertEqual(seen["history"], [{"role": "user", "content": "PRIVATE_OLD_CONVERSATION"}])
        self.assertIn("slang", seen["prompt"])
        self.assertIn("mixed-language phrasing", seen["prompt"])
        self.assertIn("ask one short, specific question", seen["prompt"])
        self.assertIn("complete usable draft", seen["prompt"])
        self.assertIn("state uncertainty", seen["prompt"])
        self.assertIn("created and developed by your owner, Govind B. Kadam", seen["prompt"])
        self.assertIn("did not create or own the Neha project", seen["prompt"])
        self.assertIn("underlying AI models", seen["prompt"])
        self.assertIn("Never reveal database row IDs, UUIDs", seen["prompt"])

    def test_gateway_includes_only_relevant_saved_memories(self):
        seen = {}
        def provider(prompt, history):
            seen["prompt"] = prompt
            return "Answer"
        gateway = NehaGateway()
        gateway.providers = [("fake", provider)]
        memories = [
            {"memory": "Neha is being developed in Termux.", "category": "project"},
            {"memory": "User likes mangoes.", "category": "food"},
            {"memory": "Neha cloud connection test 123", "category": "connection_test"},
        ]
        with patch("src.neha_gateway.is_cloud_memory_configured", return_value=True), patch(
            "src.neha_gateway.load_cloud_memories", return_value=memories
        ):
            gateway.ask("Help with Neha in Termux", user_id="owner-1")
        self.assertIn("Neha is being developed in Termux", seen["prompt"])
        self.assertNotIn("User likes mangoes", seen["prompt"])
        self.assertNotIn("Neha cloud connection test", seen["prompt"])

    def test_gateway_does_not_load_saved_memories_without_owner_identity(self):
        gateway = NehaGateway()
        gateway.providers = [("fake", lambda prompt, history: "OK")]
        with patch("src.neha_gateway.is_cloud_memory_configured", return_value=True), patch(
            "src.neha_gateway.load_cloud_memories"
        ) as load_memories:
            self.assertEqual(gateway.ask("Hello"), "OK")
        load_memories.assert_not_called()

    def test_gateway_does_not_require_history_to_be_present(self):
        gateway = NehaGateway()
        gateway.providers = [("fake", lambda prompt, history: "OK")]
        self.assertEqual(gateway.ask("Hello"), "OK")

    def test_gateway_logs_provider_reason_and_uses_fallback(self):
        gateway = NehaGateway()

        def primary(prompt, history):
            raise RuntimeError("Gemini API returned HTTP status 404.")

        gateway.providers = [
            ("gemini", primary),
            ("groq", lambda prompt, history: "Fallback answer"),
        ]

        with self.assertLogs("src.neha_gateway", level="WARNING") as captured:
            answer = gateway.ask("Hello")

        self.assertEqual(answer, "Fallback answer")
        self.assertIn("HTTP status 404", "\n".join(captured.output))


if __name__ == "__main__":
    unittest.main()
