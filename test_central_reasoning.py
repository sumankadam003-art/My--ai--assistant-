"""Tests for Neha's central reasoning and task-plan contract."""
import unittest

from src.control_plane.reasoning import (
    CentralReasoningEngine,
    TaskStatus,
)


class FakeGateway:
    def __init__(self, reply="chat reply"):
        self.reply = reply
        self.calls = []

    def ask(self, request, history=None, user_id=None):
        self.calls.append((request, history, user_id))
        return self.reply


class FakeActionBrain:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def plan(self, request, history=None):
        self.calls.append((request, history))
        if self.error:
            raise self.error
        return self.result


class CentralReasoningTests(unittest.TestCase):
    def make_engine(self, result, gateway=None):
        return CentralReasoningEngine(
            gateway=gateway or FakeGateway(),
            action_brain=FakeActionBrain(result),
        )

    def test_conversation_uses_gateway(self):
        gateway = FakeGateway("hello")
        engine = self.make_engine(
            {"status": "not_action", "message": "chat", "steps": [], "missing_fields": []},
            gateway,
        )
        result = engine.reason("Hello", [{"role": "user", "content": "Earlier"}], "owner-1")
        self.assertEqual(result.reply, "hello")
        self.assertEqual(result.task.status, TaskStatus.COMPLETED)
        self.assertEqual(gateway.calls[0][2], "owner-1")

    def test_action_plan_is_normalized_and_sequential(self):
        engine = self.make_engine({
            "status": "action",
            "message": "I can prepare this plan.",
            "steps": [
                {"tool_id": "app.google.open", "legacy_action": "open google", "arguments": {}},
                {"tool_id": "app.youtube.open", "legacy_action": "open youtube", "arguments": {}},
            ],
            "missing_fields": [],
        })
        result = engine.reason("Open Google then YouTube")
        task = result.task.to_dict()
        self.assertEqual(task["status"], "awaiting_approval")
        self.assertEqual(task["steps"][0]["depends_on"], [])
        self.assertEqual(task["steps"][1]["depends_on"], [task["steps"][0]["step_id"]])

    def test_clarification_has_no_steps(self):
        engine = self.make_engine({
            "status": "clarification", "message": "Which app?",
            "steps": [], "missing_fields": ["app"],
        })
        result = engine.reason("Open it")
        self.assertEqual(result.task.status, TaskStatus.NEEDS_CLARIFICATION)
        self.assertEqual(result.task.steps, ())
        self.assertEqual(result.task.missing_fields, ("app",))

    def test_unsupported_does_not_claim_execution(self):
        engine = self.make_engine({
            "status": "unsupported", "message": "Not supported.",
            "steps": [], "missing_fields": [],
        })
        result = engine.reason("Do unsupported thing")
        self.assertEqual(result.task.status, TaskStatus.UNSUPPORTED)
        self.assertEqual(result.task.steps, ())

    def test_planner_failure_falls_back_to_chat_without_creating_action(self):
        gateway = FakeGateway("The conversation service can still answer.")
        engine = CentralReasoningEngine(
            gateway=gateway,
            action_brain=FakeActionBrain(error=RuntimeError("provider down")),
        )
        result = engine.reason("Who created you?", user_id="owner-1")
        self.assertEqual(result.task.status, TaskStatus.COMPLETED)
        self.assertEqual(result.task.route, "conversation_fallback")
        self.assertEqual(result.reply, "The conversation service can still answer.")
        self.assertEqual(
            gateway.calls,
            [("Who created you?", [], "owner-1")],
        )
        self.assertEqual(result.task.steps, ())

    def test_invalid_step_fails_closed(self):
        engine = self.make_engine({
            "status": "action", "message": "Plan",
            "steps": [{"tool_id": "x", "legacy_action": "x", "arguments": "bad"}],
            "missing_fields": [],
        })
        result = engine.reason("Run")
        self.assertEqual(result.task.status, TaskStatus.FAILED)

    def test_empty_request_rejected(self):
        engine = self.make_engine({})
        with self.assertRaises(ValueError):
            engine.reason("   ")


if __name__ == "__main__":
    unittest.main()
