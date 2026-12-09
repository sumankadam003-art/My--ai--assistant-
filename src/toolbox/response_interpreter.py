"""Deterministic presentation policy for trusted Toolbox execution results.

This layer formats only data returned by the trusted execution pipeline. It
never executes tools, changes verification state, or converts failures to success.
"""
from typing import Any, Mapping


_VALID_MODES = frozenset({
    "silent", "direct_result", "action_confirmation", "summary", "warning",
})

# Defaults are code-owned until a profile explicitly declares a validated policy.
_DEFAULT_POLICIES = {
    "utility.calculator": "direct_result",
    "system.date_today": "direct_result",
}


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.10g}"
    if value is None:
        return "null"
    if isinstance(value, str):
        return value
    return ""


def interpret_tool_result(
    *,
    tool_id: str,
    status: str,
    data: Mapping[str, Any] | None,
    message: str = "",
    response_policy: str | None = None,
) -> dict[str, Any]:
    """Return a user-facing reply and presentation metadata for one tool result."""
    safe_data = data if isinstance(data, Mapping) else {}
    if status != "completed":
        # Never suppress failure, uncertainty, or an incomplete handoff.
        detail = message.strip() if isinstance(message, str) else ""
        return {
            "mode": "warning",
            "reply": detail or "The tool did not complete successfully. Its result is not confirmed.",
            "show_result": False,
            "show_technical_details": False,
        }

    mode = response_policy or _DEFAULT_POLICIES.get(tool_id, "summary")
    if mode not in _VALID_MODES:
        mode = "warning"

    if mode == "silent":
        return {
            "mode": mode, "reply": "", "show_result": False,
            "show_technical_details": False,
        }

    if mode == "direct_result":
        # Execution metadata is not the tool's user-facing result.
        display_data = {
            key: value for key, value in safe_data.items()
            if key not in {"verification", "execution_state", "retry_safe", "timeout_seconds"}
        }
        if "result" in display_data:
            reply = _format_value(display_data["result"])
        elif len(display_data) == 1:
            key, value = next(iter(display_data.items()))
            rendered = _format_value(value)
            reply = f"{key.replace('_', ' ').capitalize()}: {rendered}"
        elif display_data:
            reply = "; ".join(
                f"{str(key).replace('_', ' ').capitalize()}: {_format_value(value)}"
                for key, value in display_data.items()
            )
        else:
            reply = message.strip() or "The tool completed, but returned no displayable result."
        return {
            "mode": mode, "reply": reply, "show_result": bool(safe_data),
            "show_technical_details": False,
        }

    if mode == "action_confirmation":
        return {
            "mode": mode,
            "reply": message.strip() or "The requested action completed successfully.",
            "show_result": False,
            "show_technical_details": False,
        }

    if mode == "summary":
        return {
            "mode": mode,
            "reply": message.strip() or "The tool completed successfully.",
            "show_result": bool(safe_data),
            "show_technical_details": False,
        }

    return {
        "mode": "warning",
        "reply": message.strip() or "The tool completed, but its response policy is not recognized.",
        "show_result": False,
        "show_technical_details": False,
    }
