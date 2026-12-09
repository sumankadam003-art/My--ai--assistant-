"""Discover and validate owner-installed tool profiles.

The registry exposes validated metadata only. Trusted handler callables are
registered separately by ToolboxRuntime and invoked through central
authorization and execution; manifest text is never imported or executed.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple


_TOOL_ID_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*){1,3}$")
_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9 _-]{0,63}$")
_HANDLER_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*:[a-z][a-z0-9_]*$")
_ALLOWED_RISKS = frozenset({"low", "medium", "high", "critical"})
_ALLOWED_TARGETS = frozenset({"python", "android", "app_connector"})
_MAX_MANIFEST_BYTES = 65536


class ToolboxError(ValueError):
    """Raised when a tool profile is invalid or ambiguous."""


def _check_schema(schema: Any, label: str) -> None:
    """Validate the small, JSON-serializable schema subset used by Toolbox."""
    if not isinstance(schema, Mapping) or schema.get("type") != "object":
        raise ToolboxError(label + " must be an object schema.")
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(properties, Mapping) or not isinstance(required, list):
        raise ToolboxError(label + " has invalid properties or required fields.")
    if any(not isinstance(key, str) or not key for key in required):
        raise ToolboxError(label + " contains an invalid required field.")
    if schema.get("additionalProperties", True) is not False:
        raise ToolboxError(label + " must set additionalProperties to false.")
    if any(not isinstance(key, str) or not key for key in properties):
        raise ToolboxError(label + " contains an invalid property name.")
    if any(key not in properties for key in required):
        raise ToolboxError(label + " requires an undeclared property.")
    allowed_types = {"string", "integer", "number", "boolean", "object", "array"}
    for key, definition in properties.items():
        if (
            not isinstance(definition, Mapping)
            or not isinstance(definition.get("type"), str)
            or definition.get("type") not in allowed_types
        ):
            raise ToolboxError(label + " has an unsupported property schema for " + key + ".")


@dataclass(frozen=True)
class ToolProfile:
    tool_id: str
    name: str
    description: str
    category: str
    version: str
    handler: str
    execution_target: str
    required_permissions: Tuple[str, ...]
    risk: str
    requires_approval: bool
    read_only: bool
    reversible: bool
    idempotent: bool
    timeout_seconds: int
    input_schema: Mapping[str, Any]
    output_schema: Mapping[str, Any]
    response_policy: str
    package_dir: str

    def to_dict(self) -> Dict[str, Any]:
        """Return detached metadata; never expose a live handler or mutable schema."""
        return {
            "tool_id": self.tool_id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "version": self.version,
            "handler": self.handler,
            "execution_target": self.execution_target,
            "required_permissions": list(self.required_permissions),
            "risk": self.risk,
            "requires_approval": self.requires_approval,
            "read_only": self.read_only,
            "reversible": self.reversible,
            "idempotent": self.idempotent,
            "timeout_seconds": self.timeout_seconds,
            "input_schema": json.loads(json.dumps(self.input_schema)),
            "output_schema": json.loads(json.dumps(self.output_schema)),
            "response_policy": self.response_policy,
            "package_dir": self.package_dir,
            "source": "toolbox",
            "enabled": True,
        }


def _reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ToolboxError("Manifest contains a duplicate JSON key.")
        result[key] = value
    return result


def _load_profile(manifest_path: Path) -> ToolProfile:
    package_dir = manifest_path.parent
    if package_dir.is_symlink() or manifest_path.is_symlink():
        raise ToolboxError("Tool packages cannot use symbolic links.")
    try:
        if manifest_path.stat().st_size > _MAX_MANIFEST_BYTES:
            raise ToolboxError("Tool manifest is too large.")
        raw = manifest_path.read_text(encoding="utf-8")
        data = json.loads(raw, object_pairs_hook=_reject_duplicate_keys)
    except ToolboxError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ToolboxError("Tool manifest could not be read as valid UTF-8 JSON.") from None

    if not isinstance(data, dict):
        raise ToolboxError("Tool manifest must be a JSON object.")
    required_fields = {
        "schema_version", "tool_id", "name", "description", "category",
        "version", "handler", "execution_target", "required_permissions",
        "risk", "requires_approval", "read_only", "reversible", "idempotent",
        "timeout_seconds", "input_schema", "output_schema", "response_policy",
    }
    if set(data) != required_fields:
        raise ToolboxError("Tool manifest fields do not match the supported profile format.")
    if (
        not isinstance(data["schema_version"], int)
        or isinstance(data["schema_version"], bool)
        or data["schema_version"] != 1
    ):
        raise ToolboxError("Unsupported Toolbox manifest schema version.")
    if not isinstance(data["tool_id"], str) or not _TOOL_ID_RE.fullmatch(data["tool_id"]):
        raise ToolboxError("Tool ID must use a stable dotted identifier.")
    if not isinstance(data["name"], str) or not _NAME_RE.fullmatch(data["name"]):
        raise ToolboxError("Tool name is invalid.")
    for field in ("description", "category", "version"):
        value = data[field]
        if not isinstance(value, str) or not value.strip() or len(value) > 500:
            raise ToolboxError(field + " must be a non-empty short string.")
    if not isinstance(data["handler"], str) or not _HANDLER_RE.fullmatch(data["handler"]):
        raise ToolboxError("Handler must use the module:function format.")
    if not isinstance(data["execution_target"], str) or data["execution_target"] not in _ALLOWED_TARGETS:
        raise ToolboxError("Unsupported execution target.")
    permissions = data["required_permissions"]
    if (
        not isinstance(permissions, list)
        or any(not isinstance(item, str) or not item.strip() or len(item) > 100 for item in permissions)
        or len(set(permissions)) != len(permissions)
    ):
        raise ToolboxError("Required permissions must be unique non-empty strings.")
    if not isinstance(data["risk"], str) or data["risk"] not in _ALLOWED_RISKS:
        raise ToolboxError("Tool risk must be low, medium, high, or critical.")
    for field in ("requires_approval", "read_only", "reversible", "idempotent"):
        if not isinstance(data[field], bool):
            raise ToolboxError(field + " must be a boolean.")
    if data["risk"] in {"medium", "high", "critical"} and data["requires_approval"] is not True:
        raise ToolboxError("Medium-, high-, and critical-risk tools must require owner approval.")
    if (not isinstance(data["timeout_seconds"], int) or isinstance(data["timeout_seconds"], bool) or data["timeout_seconds"] not in range(1, 121)):
        raise ToolboxError("Tool timeout must be between 1 and 120 seconds.")
    _check_schema(data["input_schema"], "input_schema")
    _check_schema(data["output_schema"], "output_schema")
    if data["response_policy"] not in {"silent", "direct_result", "action_confirmation", "summary", "warning"}:
        raise ToolboxError("Response policy is not supported.")

    return ToolProfile(
        tool_id=data["tool_id"],
        name=data["name"],
        description=data["description"].strip(),
        category=data["category"].strip(),
        version=data["version"].strip(),
        handler=data["handler"],
        execution_target=data["execution_target"],
        required_permissions=tuple(permissions),
        risk=data["risk"],
        requires_approval=data["requires_approval"],
        read_only=data["read_only"],
        reversible=data["reversible"],
        idempotent=data["idempotent"],
        timeout_seconds=data["timeout_seconds"],
        input_schema=json.loads(json.dumps(data["input_schema"])),
        output_schema=json.loads(json.dumps(data["output_schema"])),
        response_policy=data["response_policy"],
        package_dir=str(package_dir),
    )


class ToolboxRegistry:
    """Read-only catalogue of validated tool profiles from a fixed directory."""

    def __init__(self, root: Optional[str] = None):
        self.root = Path(root).expanduser() if root else Path(__file__).resolve().parent / "packages"
        self._profiles: Dict[str, ToolProfile] = {}
        self._errors = []

    def discover(self):
        """Reload profiles; invalid packages are reported and never registered."""
        profiles = {}
        errors = []
        try:
            root = self.root.resolve(strict=True)
            if not root.is_dir() or self.root.is_symlink():
                raise ToolboxError("Toolbox package root must be a real directory.")
            package_dirs = sorted(root.iterdir(), key=lambda item: item.name)
        except FileNotFoundError:
            self._profiles, self._errors = {}, []
            return []
        except OSError:
            raise ToolboxError("Toolbox package directory is not accessible.") from None

        for package_dir in package_dirs:
            if package_dir.is_symlink() or not package_dir.is_dir():
                continue
            manifest_path = package_dir / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                profile = _load_profile(manifest_path)
                if profile.tool_id in profiles:
                    # Fail closed: remove the first profile too. Neither
                    # package wins a duplicate-ID collision.
                    profiles.pop(profile.tool_id, None)
                    raise ToolboxError("Duplicate tool ID; neither duplicate is trusted.")
                profiles[profile.tool_id] = profile
            except ToolboxError as exc:
                errors.append({"package": package_dir.name, "error": str(exc)})

        self._profiles = profiles
        self._errors = errors
        return self.list_profiles()

    def get(self, tool_id: str) -> ToolProfile:
        if not isinstance(tool_id, str) or tool_id not in self._profiles:
            raise ToolboxError("Tool profile is not registered.")
        return self._profiles[tool_id]

    def list_profiles(self):
        return [profile.to_dict() for profile in self._profiles.values()]

    def list_errors(self):
        return [dict(item) for item in self._errors]


def load_toolbox(root: Optional[str] = None) -> ToolboxRegistry:
    """Create and populate an isolated Toolbox registry."""
    registry = ToolboxRegistry(root=root)
    registry.discover()
    return registry
