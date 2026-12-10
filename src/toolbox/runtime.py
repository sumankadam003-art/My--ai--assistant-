"""Explicit, fail-closed runtime for trusted first-party Toolbox handlers.

Manifest handler strings are identifiers only. They are never imported dynamically.
Only handlers listed in this application-owned allowlist can execute.
"""
import json

try:
    from .packages.calculator import calculator
    from .packages.date_today import date_today
    from .packages.unit_convert import unit_convert
    from ..control_plane.execution import _validate_json_schema
except ImportError:
    from toolbox.packages.calculator import calculator
    from toolbox.packages.date_today import date_today
    from toolbox.packages.unit_convert import unit_convert
    from control_plane.execution import _validate_json_schema


_TRUSTED_HANDLERS = {
    "utility.calculator": ("calculator:run", calculator.run, "python"),
    "system.date_today": ("date_today:run", date_today.run, "python"),
    "utility.unit_convert": ("unit_convert:run", unit_convert.run, "python"),
}


class ToolboxRuntimeError(ValueError):
    """Raised when a Toolbox profile cannot be safely executed."""


class ToolboxRuntime:
    def __init__(self, registry, *, handlers=None):
        if registry is None or not callable(getattr(registry, "get", None)):
            raise TypeError("A trusted Toolbox registry is required.")
        self.registry = registry
        self._handlers = dict(_TRUSTED_HANDLERS)
        if handlers is not None:
            if not isinstance(handlers, dict):
                raise TypeError("Additional trusted handlers must be a mapping.")
            for tool_id, registration in handlers.items():
                if not isinstance(registration, (tuple, list)) or len(registration) != 3:
                    raise ValueError("Handler registration must contain name, callable, and target.")
                self.register_handler(tool_id, registration[0], registration[1], registration[2])

    def register_handler(self, tool_id, handler_name, handler, execution_target="python"):
        """Register code trusted by the application; manifest strings never import code."""
        if not isinstance(tool_id, str) or not tool_id:
            raise ValueError("A stable tool ID is required.")
        if not isinstance(handler_name, str) or not handler_name:
            raise ValueError("A trusted handler name is required.")
        if not callable(handler):
            raise TypeError("A trusted handler must be callable.")
        if execution_target != "python":
            raise ValueError("ToolboxRuntime only registers Python handlers.")
        self._handlers[tool_id] = (handler_name, handler, execution_target)

    def supports(self, tool_id):
        try:
            profile = self.registry.get(tool_id)
        except Exception:
            return False
        trusted = self._handlers.get(tool_id)
        return bool(
            trusted
            and profile.handler == trusted[0]
            and profile.execution_target == trusted[2]
        )

    def execute(self, tool_id, arguments):
        profile = self.registry.get(tool_id)
        trusted = self._handlers.get(tool_id)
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
