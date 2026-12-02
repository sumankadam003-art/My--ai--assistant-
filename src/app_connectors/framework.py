"""App-independent connector contracts and a fail-closed registry.

Connectors are trusted, explicitly registered adapters. This module does not
load arbitrary Python files, discover apps by scraping, or bypass app security.
A connector must report verification separately from whether an action ran.
"""
from copy import deepcopy
from dataclasses import dataclass
from threading import RLock
from typing import Any, Mapping, Optional, Protocol, Sequence


@dataclass(frozen=True)
class AppCapability:
    """One operation an app adapter explicitly supports."""

    capability_id: str
    description: str
    required_permissions: tuple = ()
    requires_approval: bool = True
    input_schema: Optional[Mapping[str, Any]] = None

    def __post_init__(self):
        if not isinstance(self.capability_id, str) or not self.capability_id.strip():
            raise ValueError("capability_id must be a non-empty string.")
        if not isinstance(self.description, str) or not self.description.strip():
            raise ValueError("Capability description is required.")
        if isinstance(self.required_permissions, (str, bytes)):
            raise TypeError("required_permissions must be a collection.")
        permissions = tuple(self.required_permissions)
        if any(not isinstance(p, str) or not p.strip() for p in permissions):
            raise ValueError("Permissions must be non-empty strings.")
        object.__setattr__(self, "required_permissions", permissions)
        if not isinstance(self.requires_approval, bool):
            raise TypeError("requires_approval must be boolean.")
        if self.input_schema is not None:
            if not isinstance(self.input_schema, Mapping) or self.input_schema.get("type") != "object":
                raise TypeError("input_schema must be an object schema.")
            object.__setattr__(self, "input_schema", deepcopy(dict(self.input_schema)))


@dataclass(frozen=True)
class ConnectorExecution:
    """Typed adapter result. 'ok' alone never proves an action succeeded."""

    ok: bool
    status: str
    message: str
    verification: str = "not_performed"

    def __post_init__(self):
        if not isinstance(self.ok, bool):
            raise TypeError("ok must be boolean.")
        if self.status not in {"completed", "failed", "unavailable", "unverified"}:
            raise ValueError("Unsupported connector status.")
        if self.verification not in {"verified", "not_performed", "failed"}:
            raise ValueError("Unsupported verification state.")
        if not isinstance(self.message, str):
            raise TypeError("message must be a string.")
        if self.status == "completed" and self.verification != "verified":
            raise ValueError("A completed action must be verified.")
        if self.verification == "verified" and not self.ok:
            raise ValueError("A failed action cannot be verified as successful.")


class AppConnector(Protocol):
    """Contract implemented by each supported app adapter."""

    app_id: str
    display_name: str

    def capabilities(self) -> Sequence[AppCapability]:
        ...

    def connect(self) -> bool:
        ...

    def disconnect(self) -> None:
        ...

    def is_connected(self) -> bool:
        ...

    def execute(self, capability_id: str, arguments: Mapping[str, Any]) -> ConnectorExecution:
        ...


@dataclass(frozen=True)
class ConnectorResult:
    ok: bool
    status: str
    message: str
    app_id: Optional[str] = None
    capability_id: Optional[str] = None
    verification: str = "not_performed"

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "status": self.status,
            "message": self.message,
            "app_id": self.app_id,
            "capability_id": self.capability_id,
            "verification": self.verification,
        }


def _validate_connector_arguments(schema, arguments):
    if not isinstance(schema, Mapping) or schema.get("type") != "object":
        return False
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(properties, Mapping) or not isinstance(required, list):
        return False
    if schema.get("additionalProperties") is False and set(arguments) - set(properties):
        return False
    if any(key not in arguments for key in required):
        return False
    for key, value in arguments.items():
        definition = properties.get(key)
        if definition is None:
            continue
        if not isinstance(definition, Mapping):
            return False
        expected = definition.get("type")
        if expected == "string":
            if not isinstance(value, str):
                return False
            if len(value) < definition.get("minLength", 0) or len(value) > definition.get("maxLength", 1000000):
                return False
        elif expected == "boolean" and not isinstance(value, bool):
            return False
        elif expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            return False
    return True


class AppConnectorRegistry:
    """Explicit connector registry with permission and approval gates.

    permission_checker(actor, permission) must return exactly True. Missing
    checkers deny actions that request permissions. Connectors are registered
    by trusted application code only; no dynamic module loading is performed.
    """

    def __init__(self, permission_checker=None):
        self._permission_checker = permission_checker
        self._connectors = {}
        self._capabilities = {}
        self._lock = RLock()

    def register(self, connector: AppConnector) -> bool:
        app_id = getattr(connector, "app_id", None)
        display_name = getattr(connector, "display_name", None)
        if not isinstance(app_id, str) or not app_id.strip():
            raise ValueError("Connector app_id is required.")
        if not isinstance(display_name, str) or not display_name.strip():
            raise ValueError("Connector display_name is required.")
        for method in ("capabilities", "connect", "disconnect", "is_connected", "execute"):
            if not callable(getattr(connector, method, None)):
                raise TypeError("Connector is missing required method: " + method)
        declared = connector.capabilities()
        if not isinstance(declared, (list, tuple)):
            raise TypeError("capabilities() must return a list or tuple.")
        capability_map = {}
        for capability in declared:
            if not isinstance(capability, AppCapability):
                raise TypeError("Every capability must be an AppCapability.")
            key = capability.capability_id.strip().lower()
            if key in capability_map:
                raise ValueError("Duplicate capability: " + key)
            capability_map[key] = capability
        key = app_id.strip().lower()
        with self._lock:
            if key in self._connectors:
                raise ValueError("Connector is already registered: " + key)
            self._connectors[key] = connector
            self._capabilities[key] = capability_map
        return True

    def list_apps(self):
        with self._lock:
            items = list(self._connectors.items())
        result = []
        for app_id, connector in items:
            # Connection-state reporting is observational only. A faulty
            # connector must not make its declared capabilities disappear.
            try:
                connected = connector.is_connected() is True
            except Exception:
                connected = False
            result.append({
                "app_id": app_id,
                "display_name": connector.display_name,
                "connected": connected,
                "capabilities": [
                    {
                        "capability_id": cap.capability_id,
                        "description": cap.description,
                        "required_permissions": list(cap.required_permissions),
                        "requires_approval": cap.requires_approval,
                        "input_schema": deepcopy(cap.input_schema),
                    }
                    for cap in self._capabilities[app_id].values()
                ],
            })
        return result

    def connect(self, app_id: str) -> ConnectorResult:
        key = app_id.strip().lower() if isinstance(app_id, str) else ""
        connector = self._connectors.get(key)
        if connector is None:
            return ConnectorResult(False, "not_found", "App connector is not registered.", key or None)
        try:
            connected = connector.connect() is True
        except Exception:
            connected = False
        return ConnectorResult(
            connected,
            "connected" if connected else "connection_failed",
            "App connector connected." if connected else "App connector could not connect.",
            key,
        )

    def disconnect(self, app_id: str) -> ConnectorResult:
        key = app_id.strip().lower() if isinstance(app_id, str) else ""
        connector = self._connectors.get(key)
        if connector is None:
            return ConnectorResult(False, "not_found", "App connector is not registered.", key or None)
        try:
            connector.disconnect()
            return ConnectorResult(True, "disconnected", "App connector disconnected.", key)
        except Exception:
            return ConnectorResult(False, "disconnect_failed", "App connector could not disconnect.", key)

    def execute(
        self,
        app_id: str,
        capability_id: str,
        arguments: Optional[Mapping[str, Any]] = None,
        *,
        actor: str = "owner",
        approved: bool = False,
    ) -> ConnectorResult:
        app = app_id.strip().lower() if isinstance(app_id, str) else ""
        capability_key = capability_id.strip().lower() if isinstance(capability_id, str) else ""
        if not app or not capability_key or not isinstance(actor, str) or not actor.strip():
            return ConnectorResult(False, "invalid_request", "Valid app, capability and actor are required.")
        if arguments is None:
            args = {}
        elif isinstance(arguments, Mapping):
            args = dict(arguments)
        else:
            return ConnectorResult(False, "invalid_arguments", "Arguments must be an object.", app, capability_key)

        connector = self._connectors.get(app)
        if connector is None:
            return ConnectorResult(False, "not_found", "App connector is not registered.", app, capability_key)
        capability = self._capabilities[app].get(capability_key)
        if capability is None:
            return ConnectorResult(False, "unsupported", "This app does not declare that capability.", app, capability_key)
        try:
            if connector.is_connected() is not True:
                return ConnectorResult(False, "not_connected", "Connect this app before using it.", app, capability_key)
        except Exception:
            return ConnectorResult(False, "connection_unknown", "App connection state could not be checked.", app, capability_key)

        for permission in capability.required_permissions:
            if self._permission_checker is None:
                return ConnectorResult(False, "permission_denied", "Required permission is not authorized.", app, capability_key)
            try:
                allowed = self._permission_checker(actor, permission) is True
            except Exception:
                allowed = False
            if not allowed:
                return ConnectorResult(False, "permission_denied", "Required permission is not authorized.", app, capability_key)

        if capability.requires_approval and approved is not True:
            return ConnectorResult(False, "approval_required", "Owner approval is required.", app, capability_key)
        if capability.input_schema is not None and not _validate_connector_arguments(capability.input_schema, args):
            return ConnectorResult(False, "invalid_arguments", "Arguments do not match the connector input schema.", app, capability_key)

        try:
            result = connector.execute(capability_key, args)
        except Exception:
            return ConnectorResult(False, "execution_failed", "App connector execution failed.", app, capability_key)
        if not isinstance(result, ConnectorExecution):
            return ConnectorResult(False, "invalid_connector_result", "Connector returned an invalid result.", app, capability_key)
        return ConnectorResult(
            result.ok,
            result.status,
            result.message,
            app,
            capability_key,
            result.verification,
        )
