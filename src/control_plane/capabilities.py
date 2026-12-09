"""Unified read-only catalogue for built-in actions and app connectors.

The catalogue merges trusted metadata only. It never exposes handlers, grants
permissions, changes approval requirements, or makes connectors executable.
"""
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping, Optional

try:
    from ..toolbox.registry import ToolboxRegistry
except ImportError:
    from toolbox.registry import ToolboxRegistry

try:
    from ..capability_registry import DEFAULT_CAPABILITY_REGISTRY
except ImportError:
    from capability_registry import DEFAULT_CAPABILITY_REGISTRY


class DuplicateCapabilityError(ValueError):
    """Raised when two trusted sources publish the same canonical ID."""


@dataclass(frozen=True)
class CapabilityDescriptor:
    capability_id: str
    source: str
    description: str
    app_id: str = ""
    legacy_action: str = ""
    platforms: tuple = ()
    required_permissions: tuple = ()
    risk: str = "unknown"
    requires_approval: bool = True
    input_schema: Optional[Mapping[str, Any]] = None
    output_schema: Optional[Mapping[str, Any]] = None
    execution_target: str = ""
    read_only: bool = False
    reversible: bool = False
    idempotent: bool = False
    timeout_seconds: int = 15

    def to_dict(self):
        return {
            "capability_id": self.capability_id,
            "source": self.source,
            "app_id": self.app_id,
            "legacy_action": self.legacy_action,
            "description": self.description,
            "platforms": list(self.platforms),
            "required_permissions": list(self.required_permissions),
            "risk": self.risk,
            "requires_approval": self.requires_approval,
            "input_schema": deepcopy(self.input_schema),
            "output_schema": deepcopy(self.output_schema),
            "execution_target": self.execution_target,
            "read_only": self.read_only,
            "reversible": self.reversible,
            "idempotent": self.idempotent,
            "timeout_seconds": self.timeout_seconds,
        }


class UnifiedCapabilityRegistry:
    """Live merged view over the existing trusted registries.

    Built-in capability schemas and metadata remain owned by
    CapabilityRegistry. App connector metadata remains owned by
    AppConnectorRegistry. This facade gives the control plane one stable
    discovery interface without moving execution or security policy.
    """

    def __init__(self, *, builtin_registry=None, connector_registry=None, toolbox_registry=None):
        self.builtin_registry = (
            builtin_registry if builtin_registry is not None
            else DEFAULT_CAPABILITY_REGISTRY
        )
        self.connector_registry = connector_registry
        self.toolbox_registry = toolbox_registry

    def list_capabilities(self):
        result = []
        seen = set()
        for item in self.builtin_registry.list_capabilities():
            descriptor = CapabilityDescriptor(
                capability_id=item["tool_id"],
                source="builtin",
                description=item["description"],
                legacy_action=item["legacy_action"],
                platforms=tuple(item["platforms"]),
                required_permissions=(item["permission"],),
                risk=item["risk"],
                requires_approval=item["requires_approval"],
                input_schema=item["input_schema"],
            )
            if descriptor.capability_id in seen:
                raise DuplicateCapabilityError(
                    "Duplicate canonical capability ID: " + descriptor.capability_id
                )
            result.append(descriptor.to_dict())
            seen.add(descriptor.capability_id)

        if self.toolbox_registry is not None:
            for profile in self.toolbox_registry.list_profiles():
                canonical_id = profile["tool_id"]
                if canonical_id in seen:
                    raise DuplicateCapabilityError(
                        "Duplicate canonical capability ID: " + canonical_id
                    )
                target = profile["execution_target"]
                platforms = ("android", "termux") if target == "python" else (target,)
                descriptor = CapabilityDescriptor(
                    capability_id=canonical_id,
                    source="toolbox",
                    description=profile["description"],
                    platforms=platforms,
                    required_permissions=tuple(profile["required_permissions"]),
                    risk=profile["risk"],
                    requires_approval=profile["requires_approval"],
                    input_schema=profile["input_schema"],
                    output_schema=profile["output_schema"],
                    execution_target=target,
                    read_only=profile["read_only"],
                    reversible=profile["reversible"],
                    idempotent=profile["idempotent"],
                    timeout_seconds=profile["timeout_seconds"],
                )
                result.append(descriptor.to_dict())
                seen.add(canonical_id)

        if self.connector_registry is not None:
            for app in self.connector_registry.list_apps():
                app_id = app["app_id"]
                for capability in app["capabilities"]:
                    local_id = capability["capability_id"]
                    canonical_id = f"app.{app_id}.{local_id}"
                    if canonical_id in seen:
                        raise DuplicateCapabilityError(
                            "Duplicate canonical capability ID: " + canonical_id
                        )
                    descriptor = CapabilityDescriptor(
                        capability_id=canonical_id,
                        source="app_connector",
                        app_id=app_id,
                        description=capability["description"],
                        required_permissions=tuple(capability["required_permissions"]),
                        risk="unknown",
                        requires_approval=capability["requires_approval"],
                        input_schema=capability.get("input_schema"),
                    )
                    result.append(descriptor.to_dict())
                    seen.add(canonical_id)
        return result

    def planner_catalogue(self):
        """Return only capabilities that the current chat approval path can execute.

        Connector declarations remain discoverable through list_capabilities(),
        but are excluded until a concrete connector adapter is registered and
        the chat approval flow can route connector-specific plans safely.
        """
        return [
            item for item in self.list_capabilities()
            if item.get("source") in {"builtin", "toolbox"}
        ]

    def get(self, capability_id):
        if not isinstance(capability_id, str) or not capability_id.strip():
            raise KeyError("A capability ID is required.")
        for item in self.list_capabilities():
            if item["capability_id"] == capability_id:
                return item
        raise KeyError("Capability is not registered.")

    def validate_toolbox_arguments(self, capability_id, arguments):
        """Validate Toolbox input against its owner-installed manifest schema."""
        item = self.get(capability_id)
        if item["source"] != "toolbox":
            raise ValueError("Capability is not a Toolbox tool.")
        try:
            from .execution import _validate_json_schema
        except ImportError:
            from control_plane.execution import _validate_json_schema
        _validate_json_schema(item.get("input_schema"), arguments)
        return True

    def validate_builtin_arguments(self, capability_id, arguments):
        """Delegate schema validation only for built-ins; connectors own theirs."""
        item = self.get(capability_id)
        if item["source"] != "builtin":
            raise ValueError(
                "Connector argument validation belongs to its trusted adapter."
            )
        return self.builtin_registry.validate_arguments(capability_id, arguments)
