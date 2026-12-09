"""Central dispatcher for trusted Python, Android and app-connector execution.

Every request is authorized before a trusted adapter is called. Android work is
represented as an explicit handoff: the backend cannot claim that a device-side
action completed. Model output never selects an executable handler.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

try:
    from .adapter_runner import (
        AdapterCapacityError, AdapterTimeoutError, BoundedAdapterRunner,
    )
except ImportError:
    from adapter_runner import (
        AdapterCapacityError, AdapterTimeoutError, BoundedAdapterRunner,
    )



def _validate_json_schema(schema, value, path="$"):
    """Validate the deliberately small JSON Schema subset used by connectors."""
    if not isinstance(schema, Mapping) or schema.get("type") != "object":
        raise ValueError("A trusted object input schema is required.")
    expected = schema.get("type")
    type_checks = {
        "object": lambda item: isinstance(item, Mapping),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "null": lambda item: item is None,
    }
    def validate(node_schema, node, node_path):
        kind = node_schema.get("type")
        if kind not in type_checks or not type_checks[kind](node):
            raise ValueError("Invalid value type at " + node_path)
        if "enum" in node_schema and node not in node_schema["enum"]:
            raise ValueError("Value is not allowed at " + node_path)
        if kind == "object":
            properties = node_schema.get("properties", {})
            required = node_schema.get("required", [])
            if not isinstance(properties, Mapping) or not isinstance(required, (list, tuple)):
                raise ValueError("Invalid object schema at " + node_path)
            if any(key not in node for key in required):
                raise ValueError("Missing required property at " + node_path)
            if node_schema.get("additionalProperties", True) is False:
                if any(key not in properties for key in node):
                    raise ValueError("Unexpected property at " + node_path)
            for key, child in node.items():
                if key in properties:
                    validate(properties[key], child, node_path + "." + str(key))
        elif kind == "array":
            if "items" in node_schema:
                for index, child in enumerate(node):
                    validate(node_schema["items"], child, node_path + "[" + str(index) + "]")
        elif kind == "string":
            if len(node) < node_schema.get("minLength", 0):
                raise ValueError("String is too short at " + node_path)
            if "maxLength" in node_schema and len(node) > node_schema["maxLength"]:
                raise ValueError("String is too long at " + node_path)
        elif kind in ("integer", "number"):
            if "minimum" in node_schema and node < node_schema["minimum"]:
                raise ValueError("Number is below minimum at " + node_path)
            if "maximum" in node_schema and node > node_schema["maximum"]:
                raise ValueError("Number is above maximum at " + node_path)
    validate(schema, value, path)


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
            "completed", "handoff_required", "unverified", "timed_out", "failed",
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
        self.adapter_runner = BoundedAdapterRunner(max_workers=4)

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
        except ValueError:
            return ExecutionOutcome(
                "failed", "Capability arguments failed trusted schema validation.",
                target, capability_id, "unknown",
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
            validator = getattr(registry, "validate_builtin_arguments", None)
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
        elif source == "toolbox":
            expected_target = descriptor.get("execution_target")
            if target != expected_target:
                return ExecutionOutcome(
                    "unsupported", "Tool must execute through its declared trusted target.",
                    target, capability_id, owner_id,
                )
            registry = getattr(self.authorization_service, "capability_registry", None)
            validator = getattr(registry, "validate_toolbox_arguments", None)
            if not callable(validator):
                return ExecutionOutcome(
                    "unsupported", "Trusted Toolbox argument validation is unavailable.",
                    target, capability_id, owner_id,
                )
            try:
                validator(capability_id, clean_arguments)
            except Exception:
                return ExecutionOutcome(
                    "failed", "Toolbox arguments failed trusted schema validation.",
                    target, capability_id, owner_id,
                )
        else:
            return ExecutionOutcome(
                "unsupported", "Capability source is not trusted for execution.",
                target, capability_id, owner_id,
            )

        if source == "app_connector":
            schema = descriptor.get("input_schema")
            try:
                _validate_json_schema(schema, clean_arguments)
            except Exception:
                return ExecutionOutcome(
                    "failed", "Connector arguments failed trusted schema validation.",
                    target, capability_id, owner_id,
                )

        adapter = self.adapters.get(target)
        if adapter is None:
            return ExecutionOutcome(
                "unsupported", "No trusted adapter is configured for this target.",
                target, capability_id, owner_id,
            )
        timeout_seconds = descriptor.get("timeout_seconds", 30)
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not 1 <= timeout_seconds <= 120
        ):
            timeout_seconds = 30
        try:
            result = self.adapter_runner.run(
                lambda: adapter(
                    descriptor=dict(descriptor),
                    arguments=clean_arguments,
                    owner_id=owner_id,
                ),
                timeout_seconds=timeout_seconds,
            )
        except AdapterTimeoutError:
            # A timed-out adapter may still complete a side effect. Never retry
            # automatically; the owner must reconcile the uncertain outcome.
            return ExecutionOutcome(
                "timed_out",
                "The tool exceeded its time limit. Its final result is unknown; do not retry it yet.",
                target, capability_id, owner_id,
                {"execution_state": "uncertain", "verification": "unverified",
                 "retry_safe": False, "timeout_seconds": timeout_seconds},
            )
        except AdapterCapacityError:
            return ExecutionOutcome(
                "failed", "Tool execution is busy because previous calls have not finished.",
                target, capability_id, owner_id,
                {"execution_state": "not_started", "retry_safe": True},
            )
        except Exception:
            return ExecutionOutcome(
                "failed", "The trusted execution adapter failed safely.",
                target, capability_id, owner_id,
                {"execution_state": "failed", "verification": "unverified"},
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
        clean_data = dict(data)
        if status == "completed":
            # Read-only Toolbox tools are verified by their validated result.
            # Any tool that can change state must provide explicit verification.
            if source == "toolbox" and descriptor.get("read_only") is True:
                clean_data["verification"] = "verified"
            elif clean_data.get("verification") != "verified":
                status = "unverified"
                clean_data["verification"] = "unverified"
        try:
            return ExecutionOutcome(
                status, message, target, capability_id, owner_id, clean_data,
            )
        except (TypeError, ValueError):
            return ExecutionOutcome(
                "failed", "Execution adapter returned an invalid outcome.",
                target, capability_id, owner_id,
            )
