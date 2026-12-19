import unittest
from unittest.mock import Mock

from src.request_orchestrator import RequestOrchestrator
from src.action_brain import ActionPlanningError


class RequestOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.gateway = Mock()
        self.gateway.ask.return_value = "Conversation answer"
        self.brain = Mock()
        self.orchestrator = RequestOrchestrator(self.gateway, self.brain)

    def test_action_planner_receives_unified_execution_safe_catalogue(self):
        self.brain.set_catalogue_provider.assert_called_once()
        provider = self.brain.set_catalogue_provider.call_args.args[0]
        catalogue = provider()
        self.assertTrue(catalogue)
        self.assertTrue(all(item["source"] in {"builtin", "toolbox"} for item in catalogue))
        self.assertTrue(any(item["capability_id"] == "app.youtube.open" for item in catalogue))
        self.assertTrue(any(item["capability_id"] == "utility.calculator" for item in catalogue))
        self.assertTrue(any(item["capability_id"] == "system.date_today" for item in catalogue))

    def test_normal_conversation_uses_gateway_and_passes_history_and_user(self):
        self.brain.plan.return_value = {
            "status": "not_action", "message": "Not an action",
            "steps": [], "missing_fields": [],
        }
        history = [{"role": "user", "content": "Earlier"}]
        result = self.orchestrator.handle("Explain gravity", history, "owner-1")
        self.assertEqual(result["route"], "conversation")
        self.assertEqual(result["reply"], "Conversation answer")
        self.gateway.ask.assert_called_once_with(
            "Explain gravity", history=history, user_id="owner-1"
        )

    def test_context_selection_keeps_recent_and_relevant_older_messages(self):
        self.brain.plan.return_value = {
            "status": "not_action", "message": "Not an action",
            "steps": [], "missing_fields": [],
        }
        history = [
            {"role": "user", "content": "Neha project uses Supabase cloud memory."},
            {"role": "assistant", "content": "Supabase stores selected Neha memories."},
        ] + [
            {"role": "user", "content": f"Unrelated recent topic {i}"}
            for i in range(10)
        ]
        self.orchestrator.handle("How does Neha use Supabase memory?", history)
        passed = self.gateway.ask.call_args.kwargs["history"]
        text = " ".join(item["content"] for item in passed)
        self.assertIn("Neha project uses Supabase", text)
        self.assertIn("Unrelated recent topic 9", text)
        self.assertLessEqual(len(passed), 10)

    def test_unsupported_action_returns_honest_message_without_gateway(self):
        self.brain.plan.return_value = {
            "status": "unsupported", "message": "That capability is not available yet.",
            "steps": [], "missing_fields": [],
        }
        result = self.orchestrator.handle("Delete every file on my phone")
        self.assertEqual(result["route"], "unsupported")
        self.assertEqual(result["reply"], "That capability is not available yet.")
        self.assertEqual(result["steps"], [])
        self.gateway.ask.assert_not_called()

    def test_clarification_returns_question_without_gateway_or_execution(self):
        self.brain.plan.return_value = {
            "status": "clarification", "message": "Who is the recipient?",
            "steps": [], "missing_fields": ["recipient"],
        }
        result = self.orchestrator.handle("Send a message")
        self.assertEqual(result["route"], "clarification")
        self.assertEqual(result["steps"], [])
        self.gateway.ask.assert_not_called()

    def test_action_plan_is_returned_but_never_executed(self):
        steps = [{"tool_id": "app.youtube.open", "legacy_action": "open youtube", "arguments": {}}]
        self.brain.plan.return_value = {
            "status": "action", "message": "I can open YouTube.",
            "steps": steps, "missing_fields": [],
        }
        result = self.orchestrator.handle("Open YouTube")
        self.assertEqual(result["route"], "action_plan")
        self.assertEqual(result["steps"], steps)
        self.gateway.ask.assert_not_called()

    def test_planner_outage_falls_back_to_chat_without_creating_an_action(self):
        self.brain.plan.side_effect = ActionPlanningError("provider failure")
        result = self.orchestrator.handle("Who created you?")
        self.assertEqual(result["route"], "conversation_fallback")
        self.assertEqual(result["reply"], "Conversation answer")
        self.assertEqual(result["steps"], [])
        self.gateway.ask.assert_called_once_with(
            "Who created you?", history=[], user_id=None
        )

    def test_rejects_empty_or_oversized_message(self):
        with self.assertRaises(ValueError):
            self.orchestrator.handle(" ")
        with self.assertRaises(ValueError):
            self.orchestrator.handle("x" * 10_001)
        self.brain.plan.assert_not_called()

    def test_rejects_oversized_history_list(self):
        with self.assertRaises(ValueError):
            self.orchestrator.handle("Hello", history=[{}] * 41)


if __name__ == "__main__":
    unittest.main()
