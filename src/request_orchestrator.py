"""Deterministic routing between Neha conversation and Action AI planning.

This layer routes requests only. It does not execute tools or issue approvals.
"""
try:
    from .action_brain import ActionBrain, ActionPlanningError
    from .neha_gateway import NehaGateway
    from .app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime
except ImportError:
    from action_brain import ActionBrain, ActionPlanningError
    from neha_gateway import NehaGateway
    from app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime


class RequestOrchestrator:
    """Route chat to the conversation gateway or the isolated action planner."""

    def __init__(
        self, gateway=None, action_brain=None, *,
        connector_runtime=None, screen_runtime=None,
    ):
        self.gateway = gateway or NehaGateway()
        self.action_brain = action_brain or ActionBrain()
        # The same Neha orchestrator owns conversation routing and the
        # app-connector/screen-understanding runtimes. Concrete adapters and
        # vision providers are injected by trusted application startup code.
        self.connector_runtime = connector_runtime or AppConnectorRuntime()
        self.screen_runtime = screen_runtime or ScreenUnderstandingRuntime()

    def list_connected_apps(self):
        return self.connector_runtime.apps()

    def connect_app(self, app_id):
        return self.connector_runtime.connect(app_id)

    def disconnect_app(self, app_id):
        return self.connector_runtime.disconnect(app_id)

    def execute_app_capability(
        self, app_id, capability_id, arguments=None, *,
        actor="owner", owner_approved=False,
    ):
        return self.connector_runtime.execute(
            app_id, capability_id, arguments,
            actor=actor, approved=owner_approved,
        )

    def analyse_screen(
        self, image_bytes, *, package_name, captured_at,
        screen_width, screen_height,
    ):
        return self.screen_runtime.analyse(
            image_bytes, package_name=package_name,
            captured_at=captured_at, screen_width=screen_width,
            screen_height=screen_height,
        )

    def evaluate_screen_action(
        self, observation, proposal, *, owner_approved=False, now=None,
    ):
        return self.screen_runtime.evaluate(
            observation, proposal, owner_approved=owner_approved, now=now,
        )

    def handle(self, message, history=None, user_id=None):
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Message must be a non-empty string.")
        if len(message) > 10_000:
            raise ValueError("Message is too long.")
        if history is None:
            history = []
        if not isinstance(history, list) or len(history) > 40:
            raise ValueError("History must be a list of at most 40 messages.")

        safe_history = [
            {"role": item["role"], "content": item["content"]}
            for item in history
            if isinstance(item, dict)
            and item.get("role") in ("user", "assistant")
            and isinstance(item.get("content"), str)
            and item["content"].strip()
            and len(item["content"]) <= 10_000
        ]

        try:
            plan = self.action_brain.plan(message.strip(), history=safe_history)
        except ActionPlanningError:
            # Do not silently reinterpret a failed action-planning request as chat.
            return {
                "route": "planning_error",
                "reply": "I couldn't safely interpret that request. Please rephrase it.",
                "plan": None,
                "steps": [],
            }

        if plan["status"] == "not_action":
            reply = self.gateway.ask(
                message.strip(), history=safe_history, user_id=user_id
            )
            return {
                "route": "conversation",
                "reply": str(reply),
                "plan": None,
                "steps": [],
            }

        if plan["status"] == "unsupported":
            return {
                "route": "unsupported",
                "reply": plan["message"],
                "plan": plan,
                "steps": [],
            }

        if plan["status"] == "clarification":
            return {
                "route": "clarification",
                "reply": plan["message"],
                "plan": plan,
                "steps": [],
            }

        # Planning is deliberately separate from execution. No service, approval,
        # or handler is called here; a later phase owns that transition.
        return {
            "route": "action_plan",
            "reply": plan["message"],
            "plan": plan,
            "steps": plan["steps"],
        }
