"""Central reasoning boundary for Neha.

This module unifies ordinary conversation and the existing ActionBrain planner
behind one stable task-plan contract. It only reasons and plans: it never
executes a capability, grants permission, or issues an approval receipt.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional
import time
import uuid

try:
    from ..research_controller import classify_research_intent
except ImportError:
    from research_controller import classify_research_intent


class TaskStatus(str, Enum):
    COMPLETED = "completed"
    AWAITING_APPROVAL = "awaiting_approval"
    NEEDS_CLARIFICATION = "needs_clarification"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    RESEARCH = "research"


class StepStatus(str, Enum):
    PLANNED = "planned"


@dataclass(frozen=True)
class PlannedStep:
    step_id: str
    tool_id: str
    legacy_action: str
    arguments: Mapping[str, Any]
    depends_on: tuple = ()
    status: StepStatus = StepStatus.PLANNED

    def to_dict(self) -> dict:
        return {
            "step_id": self.step_id,
            "tool_id": self.tool_id,
            "legacy_action": self.legacy_action,
            "arguments": dict(self.arguments),
            "depends_on": list(self.depends_on),
            "status": self.status.value,
        }


@dataclass(frozen=True)
class TaskPlan:
    task_id: str
    request: str
    route: str
    status: TaskStatus
    message: str
    steps: tuple = ()
    missing_fields: tuple = ()
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "request": self.request,
            "route": self.route,
            "status": self.status.value,
            "message": self.message,
            "steps": [step.to_dict() for step in self.steps],
            "missing_fields": list(self.missing_fields),
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class ReasoningResult:
    reply: str
    task: TaskPlan

    def to_dict(self) -> dict:
        return {"reply": self.reply, "task": self.task.to_dict()}


class CentralReasoningEngine:
    """Single entry point for conversation routing and action task planning.

    The existing NehaGateway and ActionBrain remain the specialist components.
    This class owns the normalized result contract used by later control-plane
    stages. It deliberately does not own approvals, execution or persistence.
    """

    def __init__(self, *, gateway, action_brain):
        if gateway is None or not callable(getattr(gateway, "ask", None)):
            raise TypeError("A compatible NehaGateway is required.")
        if action_brain is None or not callable(getattr(action_brain, "plan", None)):
            raise TypeError("A compatible ActionBrain is required.")
        self.gateway = gateway
        self.action_brain = action_brain

    @staticmethod
    def _history(history):
        if history is None:
            return []
        if not isinstance(history, list) or len(history) > 40:
            raise ValueError("History must be a list of at most 40 messages.")
        safe = []
        for item in history:
            if (
                isinstance(item, dict)
                and item.get("role") in ("user", "assistant")
                and isinstance(item.get("content"), str)
                and item["content"].strip()
                and len(item["content"]) <= 10_000
            ):
                safe.append({"role": item["role"], "content": item["content"]})
        return safe

    @staticmethod
    def _task(request, route, status, message, steps=(), missing_fields=()):
        return TaskPlan(
            task_id=uuid.uuid4().hex,
            request=request,
            route=route,
            status=status,
            message=str(message),
            steps=tuple(steps),
            missing_fields=tuple(missing_fields),
        )

    def reason(self, request: str, history=None, user_id=None) -> ReasoningResult:
        if not isinstance(request, str) or not request.strip():
            raise ValueError("Request must be a non-empty string.")
        request = request.strip()
        if len(request) > 10_000:
            raise ValueError("Request is too long.")
        safe_history = self._history(history)

        # Research is a separate read-only route. Classify it before ActionBrain
        # so public-source retrieval can never become a device-action plan.
        if classify_research_intent(request) is not None:
            message = "Research request routed to Neha's isolated public-source research controller."
            task = self._task(request, "research", TaskStatus.RESEARCH, message)
            return ReasoningResult(message, task)

        try:
            proposed = self.action_brain.plan(request, history=safe_history)
        except Exception:
            # Planner outages must not disable ordinary conversation. The
            # conversation gateway cannot execute tools; therefore this
            # fallback can answer or explain, but can never create an action
            # plan or bypass owner approval.
            try:
                reply = str(self.gateway.ask(request, history=safe_history, user_id=user_id))
                if not reply.strip():
                    raise ValueError("Conversation gateway returned an empty reply.")
                task = self._task(
                    request, "conversation_fallback", TaskStatus.COMPLETED, reply,
                )
                return ReasoningResult(reply, task)
            except Exception:
                reply = "My action-planning service is temporarily unavailable, and I couldn't reach my conversation provider either. No action was performed."
                task = self._task(
                    request, "planning_error", TaskStatus.FAILED, reply,
                )
                return ReasoningResult(reply, task)

        if not isinstance(proposed, dict):
            task = self._task(
                request, "planning_error", TaskStatus.FAILED,
                "The planning system returned an invalid result.",
            )
            return ReasoningResult(task.message, task)

        status = proposed.get("status")
        message = proposed.get("message", "")
        if not isinstance(message, str) or not message.strip():
            task = self._task(
                request, "planning_error", TaskStatus.FAILED,
                "The planning system returned an invalid message.",
            )
            return ReasoningResult(task.message, task)

        if status == "not_action":
            try:
                reply = str(self.gateway.ask(request, history=safe_history, user_id=user_id))
            except Exception:
                reply = "Neha's conversation service is temporarily unavailable."
                task = self._task(request, "conversation_error", TaskStatus.FAILED, reply)
                return ReasoningResult(reply, task)
            task = self._task(request, "conversation", TaskStatus.COMPLETED, reply)
            return ReasoningResult(reply, task)

        if status == "clarification":
            missing = proposed.get("missing_fields", [])
            if not isinstance(missing, list) or any(not isinstance(x, str) for x in missing):
                missing = []
            task = self._task(
                request, "clarification", TaskStatus.NEEDS_CLARIFICATION,
                message, missing_fields=missing,
            )
            return ReasoningResult(message, task)

        if status == "unsupported":
            task = self._task(request, "unsupported", TaskStatus.UNSUPPORTED, message)
            return ReasoningResult(message, task)

        if status != "action":
            task = self._task(
                request, "planning_error", TaskStatus.FAILED,
                "The planning system returned an unknown result.",
            )
            return ReasoningResult(task.message, task)

        raw_steps = proposed.get("steps")
        if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= 8:
            task = self._task(
                request, "planning_error", TaskStatus.FAILED,
                "The proposed task plan is invalid.",
            )
            return ReasoningResult(task.message, task)

        steps: List[PlannedStep] = []
        for index, item in enumerate(raw_steps):
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("tool_id"), str)
                or not isinstance(item.get("legacy_action"), str)
                or not isinstance(item.get("arguments"), Mapping)
            ):
                task = self._task(
                    request, "planning_error", TaskStatus.FAILED,
                    "The proposed task contains an invalid step.",
                )
                return ReasoningResult(task.message, task)
            dependencies = (steps[-1].step_id,) if steps else ()
            steps.append(PlannedStep(
                step_id=f"step_{index + 1}_{uuid.uuid4().hex[:8]}",
                tool_id=item["tool_id"],
                legacy_action=item["legacy_action"],
                arguments=dict(item["arguments"]),
                depends_on=dependencies,
            ))

        task = self._task(
            request, "action_plan", TaskStatus.AWAITING_APPROVAL,
            message, steps=steps,
        )
        return ReasoningResult(message, task)
