"""Central dispatcher for trusted Python, Android and app-connector execution.

Every request is authorized before a trusted adapter is called. Android work is
represented as an explicit handoff: the backend cannot claim that a device-side
action completed. Model output never selects an executable handler.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional


@dataclass(frozen=True)
class ExecutionOutcome:
    status: str
    message: str
    target: str
    capability_id: str
    owner_id: str
    data: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.status not in {
            "completed", "handoff_required", "unverified", "failed",
            "unsupported", "authorization_denied",
        }:
            raise ValueError("Unsupported execution outcome status.")
        if not all(isinstance(value, str) and value for value in (
            self.message, self.target, self.capability_id, self.owner_id
        )):
            raise ValueError("Execution outcome metadata must be non-empty strings.")
        if not isinstance(self.data, Mapping):
            raise TypeError("Execution outcome data must be an object.")
        if self.status == "completed" and self.target == "android":
            raise ValueError("The backend cannot report Android handoffs as completed.")

    def to_dict(self):
        return {
            "status": self.status,
            "message": self.message,
            "target": self.target,
            "capability_id": self.capability_id,
            "owner_id": self.owner_id,
            "data": dict(self.data),
        }


class CentralExecutionEngine:
    """Authorize once, validate trusted metadata, then route to an adapter.

    Adapters are injected by application startup code. There is no dynamic
    import, shell execution, model-supplied handler, or implicit fallback.
    """

    VALID_TARGETS = frozenset({"python", "android", "app_connector"})

    def __init__(self, *, authorization_service, adapters: Mapping[str, Callable]):
        if authorization_service is None or not callable(
            getattr(authorization_service, "authorize_execution", None)
        ):
            raise TypeError("A central authorization service is required.")
        if not isinstance(adapters, Mapping):
            raise TypeError("Execution adapters must be a mapping.")
        clean = {}
        for target, adapter in adapters.items():
            if target not in self.VALID_TARGETS:
                raise ValueError("Unsupported execution target: " + str(target))
            if not callable(adapter):
                raise TypeError("Every execution adapter must be callable.")
            clean[target] = adapter
        self.authorization_service = authorization_service
        self.adapters = clean

    def execute(
        self, access_token: str, capability_id: str,
        arguments: Optional[Mapping[str, Any]] = None, *,
        target: str, approval_token: Optional[str] = None,
    ) -> ExecutionOutcome:
        if not isinstance(target, str) or target not in self.VALID_TARGETS:
            raise ValueError("Unsupported execution target.")
        if not isinstance(capability_id, str) or not capability_id.strip():
            raise ValueError("A valid capability ID is required.")
        if not isinstance(arguments, Mapping):
            raise ValueError("Execution arguments must be an object.")
        clean_arguments = dict(arguments)

        try:
            authorization = self.authorization_service.authorize_execution(
                access_token, capability_id, clean_arguments, approval_token,
            )
        except Exception:
            return ExecutionOutcome(
                "authorization_denied", "Owner authorization or approval failed.",
                target, capability_id, "unknown",
            )

        descriptor = authorization.get("descriptor")
        owner_id = authorization.get("owner_id")
        if not isinstance(descriptor, Mapping) or not isinstance(owner_id, str) or not owner_id:
            return ExecutionOutcome(
                "authorization_denied", "Authorization context is invalid.",
                target, capability_id, "unknown",
            )

        source = descriptor.get("source")
        platforms = descriptor.get("platforms", [])
        if not isinstance(platforms, (list, tuple)):
            return ExecutionOutcome(
                "unsupported", "Capability platform metadata is invalid.",
                target, capability_id, owner_id,
            )
        if source == "app_connector":
            if target != "app_connector":
                return ExecutionOutcome(
                    "unsupported", "Capability must execute through its app connector.",
                    target, capability_id, owner_id,
                )
            registry = getattr(self.authorization_service, "capability_registry", None)
            validator = getattr(registry, "validate_arguments", None)
            if not callable(validator):
                return ExecutionOutcome("unsupported", "Trusted connector input validation is unavailable.", target, capability_id, owner_id)
            try:
                validator(capability_id, clean_arguments)
            except Exception:
                return ExecutionOutcome("failed", "Connector arguments failed trusted schema validation.", target, capability_id, owner_id)
        elif source == "builtin":
            if target == "app_connector":
                return ExecutionOutcome(
                    "unsupported", "Built-in capabilities cannot use connector execution.",
                    target, capability_id, owner_id,
                )
            required_platform = "termux" if target == "python" else "android"
            if required_platform not in platforms:
                return ExecutionOutcome(
                    "unsupported", "Capability is not declared for this execution platform.",
                    target, capability_id, owner_id,
                )
            registry = getattr(self.authorization_service, "capability_registry", None)
            validator = getattr(registry, "validate_arguments", None)
            if not callable(validator):
                return ExecutionOutcome(
                    "unsupported", "Trusted built-in argument validation is unavailable.",
                    target, capability_id, owner_id,
                )
            try:
                validator(capability_id, clean_arguments)
            except Exception:
                return ExecutionOutcome(
                    "failed", "Capability arguments failed trusted schema validation.",
                    target, capability_id, owner_id,
                )
        else:
            return ExecutionOutcome(
                "unsupported", "Capability source is not trusted for execution.",
                target, capability_id, owner_id,
            )

        adapter = self.adapters.get(target)
        if adapter is None:
            return ExecutionOutcome(
                "unsupported", "No trusted adapter is configured for this target.",
                target, capability_id, owner_id,
            )
        try:
            result = adapter(
                descriptor=dict(descriptor),
                arguments=clean_arguments,
                owner_id=owner_id,
            )
        except Exception:
            return ExecutionOutcome(
                "failed", "The trusted execution adapter failed safely.",
                target, capability_id, owner_id,
            )

        if isinstance(result, ExecutionOutcome):
            if (
                result.target != target
                or result.capability_id != capability_id
                or result.owner_id != owner_id
            ):
                return ExecutionOutcome(
                    "failed", "Execution adapter returned mismatched metadata.",
                    target, capability_id, owner_id,
                )
            return result
        if not isinstance(result, Mapping):
            return ExecutionOutcome(
                "failed", "Execution adapter returned an invalid result.",
                target, capability_id, owner_id,
            )
        status, message, data = (
            result.get("status"), result.get("message"), result.get("data", {})
        )
        if status not in {"completed", "handoff_required", "unverified", "failed", "unsupported"}:
            return ExecutionOutcome(
                "failed", "Execution adapter returned an unsupported status.",
                target, capability_id, owner_id,
            )
        if not isinstance(message, str) or not message or not isinstance(data, Mapping):
            return ExecutionOutcome(
                "failed", "Execution adapter returned malformed result data.",
                target, capability_id, owner_id,
            )
        try:
            return ExecutionOutcome(
                status, message, target, capability_id, owner_id, dict(data),
            )
        except (TypeError, ValueError):
            return ExecutionOutcome(
                "failed", "Execution adapter returned an invalid outcome.",
                target, capability_id, owner_id,
            )
