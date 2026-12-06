"""Real component-boundary tests for intent-to-task planning.

The provider is deterministic so these tests verify orchestration, schemas,
capability selection, and safety contracts—not LLM semantic accuracy.
"""
import json
import unittest
from unittest.mock import Mock

from src.action_brain import ActionBrain
from src.request_orchestrator import RequestOrchestrator


def response(status, steps=None, missing=None, message="Test plan"):
    return json.dumps({
        "status": status,
        "message": message,
        "steps": steps or [],
        "missing_fields": missing or [],
    })


class ActionPlanningIntegrationTests(unittest.TestCase):
    def make_orchestrator(self, provider):
        gateway = Mock()
        gateway.ask.return_value = "Here is the explanation."
        brain = ActionBrain(providers=[("deterministic-test-provider", provider)])
        return RequestOrchestrator(gateway=gateway, action_brain=brain), gateway

    def test_informal_indirect_request_routes_to_registered_capability(self):
        def provider(prompt, history):
            self.assertIn("Could you bring up YouTube?", prompt)
            return response("action", [{"tool_id": "app.youtube.open", "arguments": {}}])

        orchestrator, gateway = self.make_orchestrator(provider)
        result = orchestrator.handle("Could you bring up YouTube?")
        self.assertEqual(result["route"], "action_plan")
        self.assertEqual(result["steps"][0]["tool_id"], "app.youtube.open")
        self.assertEqual(result["steps"][0]["arguments"], {})
        gateway.ask.assert_not_called()

    def test_question_about_action_stays_conversation_and_does_not_execute(self):
        def provider(prompt, history):
            self.assertIn("How do I open YouTube?", prompt)
            return response("not_action", message="This is an informational question.")

        orchestrator, gateway = self.make_orchestrator(provider)
        result = orchestrator.handle("How do I open YouTube?")
        self.assertEqual(result["route"], "conversation")
        self.assertEqual(result["steps"], [])
        gateway.ask.assert_called_once()

    def test_clarification_then_answer_produces_schema_valid_plan(self):
        prompts = []

        def provider(prompt, history):
            prompts.append(prompt)
            current_request = prompt.split("\\nUSER REQUEST:\\n", 1)[-1].strip()
            if current_request == "Send a text":
                return response(
                    "clarification", missing=["recipient", "message"],
                    message="Who should receive it, and what should it say?",
                )
            return response("action", [{
                "tool_id": "messaging.sms.compose",
                "arguments": {
                    "recipient": "+919876543210",
                    "message": "I'll be late.",
                },
            }], message="I'll prepare the SMS for your review.")

        orchestrator, gateway = self.make_orchestrator(provider)
        first = orchestrator.handle("Send a text")
        self.assertEqual(first["route"], "clarification")
        self.assertEqual(first["steps"], [])
        self.assertEqual(first["plan"]["missing_fields"], ["recipient", "message"])

        history = [
            {"role": "user", "content": "Send a text"},
            {"role": "assistant", "content": first["reply"]},
            {"role": "user", "content": "Send it to +919876543210 and say I'll be late."},
        ]
        second = orchestrator.handle(
            "Send it to +919876543210 and say I'll be late.", history=history,
        )
        self.assertEqual(second["route"], "action_plan")
        self.assertEqual(second["steps"][0]["tool_id"], "messaging.sms.compose")
        self.assertEqual(second["steps"][0]["arguments"]["recipient"], "+919876543210")
        self.assertIn("Who should receive it", prompts[1])
        self.assertEqual(gateway.call_count, 0)

    def test_unknown_or_unregistered_capability_never_becomes_a_plan(self):
        def provider(prompt, history):
            return response("action", [{"tool_id": "device.run_shell", "arguments": {}}])

        orchestrator, gateway = self.make_orchestrator(provider)
        # Invalid model output is rejected by ActionBrain; the reasoning layer
        # may fall back to ordinary chat, but it must not return an action step.
        result = orchestrator.handle("Run an arbitrary shell command")
        self.assertNotEqual(result["route"], "action_plan")
        self.assertEqual(result["steps"], [])
        gateway.assert_not_called()


if __name__ == "__main__":
    unittest.main()
