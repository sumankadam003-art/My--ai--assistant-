"""Research routing must bypass ActionBrain and preserve ordinary chat."""
import unittest

from control_plane.reasoning import CentralReasoningEngine
from request_orchestrator import RequestOrchestrator


class CountingActionBrain:
    def __init__(self):
        self.calls = 0
    def plan(self, request, history=None):
        self.calls += 1
        return {"status": "not_action", "message": "Conversation"}


class FakeGateway:
    def ask(self, request, history=None, user_id=None):
        return "ordinary reply"


class FakeResearchController:
    def __init__(self):
        self.calls = []
    def run(self, message, *, owner_id=None):
        self.calls.append((message, owner_id))
        return {"reply": "Research result", "research": {"status": "completed", "mode": "quick", "sources": [], "findings": []}}


class ResearchRoutingTests(unittest.TestCase):
    def test_reasoning_classifies_research_before_action_planner(self):
        action_brain = CountingActionBrain()
        engine = CentralReasoningEngine(gateway=FakeGateway(), action_brain=action_brain)
        result = engine.reason("Research: climate policy")
        self.assertEqual(result.task.route, "research")
        self.assertEqual(action_brain.calls, 0)

    def test_orchestrator_uses_isolated_controller(self):
        orchestrator = RequestOrchestrator.__new__(RequestOrchestrator)
        orchestrator.reasoning_engine = CentralReasoningEngine(
            gateway=FakeGateway(), action_brain=CountingActionBrain()
        )
        orchestrator.research_controller = FakeResearchController()
        result = orchestrator.handle("Research: climate policy", user_id="owner-id")
        self.assertEqual(result["route"], "research")
        self.assertEqual(result["reply"], "Research result")
        self.assertEqual(result["research"]["mode"], "quick")
        self.assertEqual(orchestrator.research_controller.calls, [("Research: climate policy", "owner-id")])

    def test_ordinary_chat_still_uses_action_planner(self):
        action_brain = CountingActionBrain()
        engine = CentralReasoningEngine(gateway=FakeGateway(), action_brain=action_brain)
        result = engine.reason("Hello Neha")
        self.assertEqual(result.task.route, "conversation")
        self.assertEqual(action_brain.calls, 1)


if __name__ == "__main__":
    unittest.main()
