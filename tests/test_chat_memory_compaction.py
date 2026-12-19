import unittest
from unittest.mock import patch

from src.neha_gateway import NehaGateway


class ChatMemoryCompactionTests(unittest.TestCase):
    def test_extracts_and_saves_durable_memories_through_existing_store(self):
        gateway = NehaGateway()
        gateway.providers = [("test", lambda prompt, history: '["Prefers concise, direct answers.", "Building Neha AI assistant."]')]
        with patch("src.neha_gateway.is_cloud_memory_configured", return_value=True), \
             patch("src.neha_gateway.save_cloud_memory", return_value=True) as save:
            result = gateway.extract_and_save_memories(
                [{"role": "user", "content": "I prefer concise, direct answers."}],
                "owner",
            )
        self.assertEqual(result, {"success": True, "saved": 2})
        self.assertEqual(save.call_count, 2)

    def test_invalid_provider_output_fails_without_saving(self):
        gateway = NehaGateway()
        gateway.providers = [("test", lambda prompt, history: "not json")]
        with patch("src.neha_gateway.is_cloud_memory_configured", return_value=True), \
             patch("src.neha_gateway.save_cloud_memory") as save:
            result = gateway.extract_and_save_memories(
                [{"role": "user", "content": "hello"}], "owner"
            )
        self.assertEqual(result, {"success": False, "saved": 0})
        save.assert_not_called()

    def test_memory_save_failure_prevents_success(self):
        gateway = NehaGateway()
        gateway.providers = [("test", lambda prompt, history: '["A durable preference."]')]
        with patch("src.neha_gateway.is_cloud_memory_configured", return_value=True), \
             patch("src.neha_gateway.save_cloud_memory", return_value=False):
            result = gateway.extract_and_save_memories(
                [{"role": "user", "content": "I prefer tea."}], "owner"
            )
        self.assertEqual(result, {"success": False, "saved": 0})


if __name__ == "__main__":
    unittest.main()
