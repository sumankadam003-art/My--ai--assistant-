"""Explicit, fail-closed runtime for trusted first-party Toolbox handlers.

Manifest handler strings are identifiers only. They are never imported dynamically.
Only handlers listed in this application-owned allowlist can execute.
"""
import json

try:
    from .packages.calculator import calculator
    from .packages.date_today import date_today
    from ..control_plane.execution import _validate_json_schema
except ImportError:
    from toolbox.packages.calculator import calculator
    from toolbox.packages.date_today import date_today
    from control_plane.execution import _validate_json_schema


_TRUSTED_HANDLERS = {
    "utility.calculator": ("calculator:run", calculator.run, "python"),
    "system.date_today": ("date_today:run", date_today.run, "python"),
}


class ToolboxRuntimeError(ValueError):
    """Raised when a Toolbox profile cannot be safely executed."""


class ToolboxRuntime:
    def __init__(self, registry):
        if registry is None or not callable(getattr(registry, "get", None)):
            raise TypeError("A trusted Toolbox registry is required.")
        self.registry = registry

    def supports(self, tool_id):
        try:
            profile = self.registry.get(tool_id)
        except Exception:
            return False
        trusted = _TRUSTED_HANDLERS.get(tool_id)
        return bool(
            trusted
            and profile.handler == trusted[0]
            and profile.execution_target == trusted[2]
        )

    def execute(self, tool_id, arguments):
        profile = self.registry.get(tool_id)
        trusted = _TRUSTED_HANDLERS.get(tool_id)
        if trusted is None:
            raise ToolboxRuntimeError("No application-trusted handler is registered for this tool.")
        expected_handler, handler, expected_target = trusted
        if profile.handler != expected_handler or profile.execution_target != expected_target:
            raise ToolboxRuntimeError("Tool profile does not match its trusted handler registration.")
        if not isinstance(arguments, dict):
            raise ToolboxRuntimeError("Tool arguments must be an object.")
        _validate_json_schema(profile.input_schema, arguments)

        # Every executable handler is selected from the static allowlist above.
        # Third-party profile code is never imported or evaluated.
        result = handler(dict(arguments))
        if not isinstance(result, dict):
            raise ToolboxRuntimeError("Tool handler returned an invalid result.")
        _validate_json_schema(profile.output_schema, result)
        try:
            encoded = json.dumps(result, allow_nan=False, separators=(",", ":"))
            clean_result = json.loads(encoded)
        except (TypeError, ValueError, OverflowError):
            raise ToolboxRuntimeError("Tool handler returned non-JSON or non-finite output.") from None
        return {
            "status": "completed",
            "message": "Tool completed successfully.",
            "data": clean_result,
        }
