"""Unified read-only catalogue for built-in actions and app connectors.

The catalogue merges trusted metadata only. It never exposes handlers, grants
permissions, changes approval requirements, or makes connectors executable.
"""
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping, Optional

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
        }


class UnifiedCapabilityRegistry:
    """Live merged view over the existing trusted registries.

    Built-in capability schemas and metadata remain owned by
    CapabilityRegistry. App connector metadata remains owned by
    AppConnectorRegistry. This facade gives the control plane one stable
    discovery interface without moving execution or security policy.
    """

    def __init__(self, *, builtin_registry=None, connector_registry=None):
        self.builtin_registry = (
            builtin_registry if builtin_registry is not None
            else DEFAULT_CAPABILITY_REGISTRY
        )
        self.connector_registry = connector_registry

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

    def get(self, capability_id):
        if not isinstance(capability_id, str) or not capability_id.strip():
            raise KeyError("A capability ID is required.")
        for item in self.list_capabilities():
            if item["capability_id"] == capability_id:
                return item
        raise KeyError("Capability is not registered.")

    def validate_arguments(self, capability_id, arguments):
        """Validate a capability against its trusted declared input schema."""
        item = self.get(capability_id)
        if item["source"] == "builtin":
            return self.builtin_registry.validate_arguments(capability_id, arguments)
        schema = item.get("input_schema")
        if not isinstance(schema, Mapping) or schema.get("type") != "object":
            raise ValueError("Connector capability has no trusted input schema.")
        if not isinstance(arguments, Mapping):
            raise ValueError("Arguments must be an object.")
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        if not isinstance(properties, Mapping) or not isinstance(required, list):
            raise ValueError("Connector input schema is malformed.")
        if schema.get("additionalProperties") is False and set(arguments) - set(properties):
            raise ValueError("Unexpected connector argument field.")
        if any(key not in arguments for key in required):
            raise ValueError("A required connector argument is missing.")
        for key, value in arguments.items():
            definition = properties.get(key)
            if definition is None:
                continue
            expected = definition.get("type") if isinstance(definition, Mapping) else None
            if expected == "string":
                if not isinstance(value, str):
                    raise ValueError(key + " must be a string.")
                if len(value) < definition.get("minLength", 0) or len(value) > definition.get("maxLength", 1000000):
                    raise ValueError(key + " has an invalid length.")
            elif expected == "boolean" and not isinstance(value, bool):
                raise ValueError(key + " must be a boolean.")
            elif expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
                raise ValueError(key + " must be an integer.")
        return True

    def validate_builtin_arguments(self, capability_id, arguments):
        """Backward-compatible built-in schema validator."""
        item = self.get(capability_id)
        if item["source"] != "builtin":
            raise ValueError("This is not a built-in capability.")
        return self.builtin_registry.validate_arguments(capability_id, arguments)
