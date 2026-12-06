"""Unified read-only catalogue for built-in actions and app connectors.

The catalogue merges trusted metadata only. It never exposes handlers, grants
permissions, changes approval requirements, or makes connectors executable.
"""
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping, Optional
from types import SimpleNamespace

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
                        platforms=("android",),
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

    def validate_builtin_arguments(self, capability_id, arguments):
        """Delegate schema validation only for built-ins; connectors own theirs."""
        item = self.get(capability_id)
        if item["source"] != "builtin":
            raise ValueError(
                "Connector argument validation belongs to its trusted adapter."
            )
        return self.builtin_registry.validate_arguments(capability_id, arguments)


class PlannerCapabilityRegistry:
    """Unified registry adapter consumed by the ActionBrain planner."""

    def __init__(self, unified_registry):
        if unified_registry is None or not callable(getattr(unified_registry, 'list_capabilities', None)):
            raise TypeError('A unified capability registry is required.')
        self.unified_registry = unified_registry

    def _planner_items(self):
        connected_apps = {}
        connectors = getattr(self.unified_registry, 'connector_registry', None)
        if connectors is not None:
            for app in connectors.list_apps():
                connected_apps[app['app_id']] = app.get('connected') is True
        items = []
        for item in self.unified_registry.list_capabilities():
            if item.get('source') == 'app_connector':
                if connected_apps.get(item.get('app_id')) is not True:
                    continue
                schema = item.get('input_schema')
                if not isinstance(schema, Mapping) or schema.get('type') != 'object':
                    continue
            items.append({
                'tool_id': item['capability_id'],
                'legacy_action': item.get('legacy_action', ''),
                'source': item['source'],
                'app_id': item.get('app_id', ''),
                'description': item['description'],
                'platforms': list(item.get('platforms', ())),
                'required_permissions': list(item.get('required_permissions', ())),
                'risk': item.get('risk', 'unknown'),
                'requires_approval': item.get('requires_approval', True),
                'input_schema': item.get('input_schema'),
            })
        return items

    def list_capabilities(self):
        return self._planner_items()

    def get(self, capability_id):
        for item in self._planner_items():
            if item['tool_id'] == capability_id:
                return SimpleNamespace(**item)
        raise KeyError('Capability is not registered or not ready.')

    def validate_arguments(self, capability_id, arguments):
        item = self.unified_registry.get(capability_id)
        if item.get('source') == 'builtin':
            return self.unified_registry.validate_builtin_arguments(capability_id, arguments)
        if item.get('source') != 'app_connector' or not isinstance(item.get('input_schema'), Mapping):
            raise ValueError('Connector capability has no trusted input schema.')
        try:
            from .execution import _validate_json_schema
        except ImportError:
            from control_plane.execution import _validate_json_schema
        _validate_json_schema(item['input_schema'], arguments)
        return True
