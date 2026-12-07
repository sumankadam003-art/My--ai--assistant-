"""Deterministic routing between Neha conversation and Action AI planning.

This layer routes requests only. It does not execute tools or issue approvals.
"""
try:
    from .conversation_context import select_relevant_history
    from .action_brain import ActionBrain, ActionPlanningError
    from .neha_gateway import NehaGateway
    from .app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime
    from .control_plane.reasoning import CentralReasoningEngine
    from .control_plane.capabilities import UnifiedCapabilityRegistry
    from .capability_registry import CapabilityRegistry
except ImportError:
    from conversation_context import select_relevant_history
    from action_brain import ActionBrain, ActionPlanningError
    from neha_gateway import NehaGateway
    from app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime
    from control_plane.reasoning import CentralReasoningEngine
    from control_plane.capabilities import UnifiedCapabilityRegistry
    from capability_registry import CapabilityRegistry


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
        # One live, read-only catalogue combines trusted built-ins and app
        # connector declarations. Execution remains with their existing owners.
        builtin_registry = getattr(self.action_brain, "registry", None)
        if not isinstance(builtin_registry, CapabilityRegistry):
            builtin_registry = None
        self.capability_registry = UnifiedCapabilityRegistry(
            builtin_registry=builtin_registry,
            connector_registry=self.connector_runtime.registry,
        )
        # Feed the planner from the same live trusted catalogue used by
        # capability discovery. The catalogue deliberately excludes connector
        # declarations until chat has a connector-specific approval route.
        set_catalogue = getattr(self.action_brain, "set_catalogue_provider", None)
        if callable(set_catalogue):
            set_catalogue(self.capability_registry.planner_catalogue)
        # Construct the reasoning layer only when chat routing is requested.
        # This keeps connector-only use cases and lightweight integrations
        # from requiring chat-capable gateway/planner objects at initialization.
        self.reasoning_engine = None

    def list_capabilities(self):
        return self.capability_registry.list_capabilities()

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
        """Preserve the API contract while routing through the central planner."""
        if self.reasoning_engine is None:
            self.reasoning_engine = CentralReasoningEngine(
                gateway=self.gateway, action_brain=self.action_brain,
            )
        # Preserve API history validation before reducing it for model context.
        if history is not None and (not isinstance(history, list) or len(history) > 40):
            raise ValueError("History must be a list of at most 40 messages.")
        # Keep the persisted transcript separate from the bounded model context.
        bounded_history = select_relevant_history(message, history)
        result = self.reasoning_engine.reason(
            message, history=bounded_history, user_id=user_id,
        )
        task = result.task
        plan = None
        if task.route == "action_plan":
            plan = {
                "status": "action",
                "message": task.message,
                "steps": [
                    {
                        "tool_id": step.tool_id,
                        "legacy_action": step.legacy_action,
                        "arguments": dict(step.arguments),
                    }
                    for step in task.steps
                ],
                "missing_fields": [],
            }
        elif task.route == "clarification":
            plan = {
                "status": "clarification",
                "message": task.message,
                "steps": [],
                "missing_fields": list(task.missing_fields),
            }
        elif task.route == "unsupported":
            plan = {
                "status": "unsupported",
                "message": task.message,
                "steps": [],
                "missing_fields": [],
            }

        return {
            "route": task.route,
            "reply": result.reply,
            "plan": plan,
            "steps": plan["steps"] if plan and task.route == "action_plan" else [],
            "task": task.to_dict(),
        }
