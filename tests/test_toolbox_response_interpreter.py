import pytest

from src.toolbox.response_interpreter import interpret_tool_result


def test_calculator_result_is_returned_as_formatted_number():
    result = interpret_tool_result(
        tool_id="utility.calculator", status="completed",
        data={"result": 30492}, message="Tool completed successfully.",
    )
    assert result["mode"] == "direct_result"
    assert result["reply"] == "30,492"
    assert result["show_result"] is True


@pytest.mark.parametrize("status", ["failed", "timed_out", "unverified", "handoff_required"])
def test_non_completed_result_is_never_suppressed(status):
    result = interpret_tool_result(
        tool_id="utility.calculator", status=status,
        data={"result": 42}, message="The outcome is uncertain.",
        response_policy="silent",
    )
    assert result["mode"] == "warning"
    assert result["reply"] == "The outcome is uncertain."


def test_silent_policy_hides_successful_internal_result():
    result = interpret_tool_result(
        tool_id="memory.save", status="completed",
        data={"saved": True}, response_policy="silent",
    )
    assert result["reply"] == ""
    assert result["show_result"] is False


def test_action_confirmation_uses_execution_message():
    result = interpret_tool_result(
        tool_id="reminder.create", status="completed",
        data={"id": "abc"}, message="Reminder created.",
        response_policy="action_confirmation",
    )
    assert result["reply"] == "Reminder created."
    assert result["show_result"] is False


def test_unknown_policy_fails_closed_to_warning():
    result = interpret_tool_result(
        tool_id="utility.example", status="completed",
        data={"result": "unexpected"}, response_policy="invented",
    )
    assert result["mode"] == "warning"
    assert "not recognized" in result["reply"]
