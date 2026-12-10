import json

import pytest

from src.action_brain import ActionBrain
from src import app_api
from src.capability_registry import CapabilityRegistry
from src.control_plane.authorization import (
    CentralAuthorizationService,
    CapabilityAuthorizationError,
)
from src.control_plane.capabilities import UnifiedCapabilityRegistry
from src.control_plane.execution import CentralExecutionEngine
from src.toolbox.registry import ToolboxRegistry, load_toolbox
from src.request_orchestrator import RequestOrchestrator
from src.toolbox.runtime import ToolboxRuntime


def make_registry():
    return UnifiedCapabilityRegistry(
        builtin_registry=CapabilityRegistry(capabilities=()),
        toolbox_registry=load_toolbox(),
    )


def test_toolbox_profiles_appear_in_unified_catalogue_without_handler_metadata():
    registry = make_registry()
    calculator = registry.get("utility.calculator")
    date_tool = registry.get("system.date_today")

    assert calculator["source"] == "toolbox"
    assert calculator["execution_target"] == "python"
    assert calculator["risk"] == "low"
    assert calculator["requires_approval"] is False
    assert "handler" not in calculator
    assert date_tool["source"] == "toolbox"
    assert {item["capability_id"] for item in registry.planner_catalogue()} == {
        "utility.calculator", "system.date_today", "utility.unit_convert"
    }


def test_action_brain_can_plan_a_validated_toolbox_capability():
    registry = make_registry()
    raw = json.dumps({
        "status": "action",
        "message": "I can calculate that.",
        "steps": [{
            "tool_id": "utility.calculator",
            "arguments": {"expression": "8 * 9"},
        }],
        "missing_fields": [],
    })
    brain = ActionBrain(
        providers=[("test", lambda _prompt, _history: raw)],
        platform="android",
        catalogue_provider=registry.planner_catalogue,
    )

    plan = brain.plan("Calculate 8 times 9")

    assert plan["status"] == "action"
    assert plan["steps"] == [{
        "tool_id": "utility.calculator",
        "legacy_action": "",
        "arguments": {"expression": "8 * 9"},
    }]


def test_action_brain_rejects_invalid_toolbox_arguments():
    registry = make_registry()
    raw = json.dumps({
        "status": "action",
        "message": "Calculating.",
        "steps": [{
            "tool_id": "utility.calculator",
            "arguments": {"expression": "2 + 2", "unexpected": True},
        }],
        "missing_fields": [],
    })
    brain = ActionBrain(
        providers=[("test", lambda _prompt, _history: raw)],
        platform="android",
        catalogue_provider=registry.planner_catalogue,
    )

    with pytest.raises(ValueError):
        brain.plan("Calculate")


def test_runtime_executes_only_explicitly_allowlisted_handlers():
    registry = load_toolbox()
    runtime = ToolboxRuntime(registry)

    assert runtime.supports("utility.calculator")
    assert runtime.supports("system.date_today")
    assert not runtime.supports("utility.unknown")

    result = runtime.execute("utility.calculator", {"expression": "6 * 7"})
    assert result["status"] == "completed"
    assert result["data"] == {"result": 42}


def test_runtime_rejects_invalid_arguments_before_handler_execution():
    runtime = ToolboxRuntime(load_toolbox())

    with pytest.raises(ValueError):
        runtime.execute(
            "utility.calculator",
            {"expression": "1 + 1", "handler": "os:system"},
        )


def test_central_authorization_and_execution_run_low_risk_toolbox_tool():
    registry = make_registry()
    runtime = ToolboxRuntime(registry.toolbox_registry)
    authorization = CentralAuthorizationService(
        owner_id="owner-1",
        session_verifier=lambda token: {"id": "owner-1"} if token == "valid-session" else None,
        capability_registry=registry,
        permission_checker=lambda _owner, _permission: True,
    )
    engine = CentralExecutionEngine(
        authorization_service=authorization,
        adapters={
            "python": lambda descriptor, arguments, owner_id: runtime.execute(
                descriptor["capability_id"], dict(arguments),
            ),
        },
    )

    outcome = engine.execute(
        "valid-session",
        "utility.calculator",
        {"expression": "9 * 9"},
        target="python",
    )

    assert outcome.status == "completed", outcome.to_dict()
    assert outcome.data["result"] == 81
    assert outcome.data["verification"] == "verified"


def test_toolbox_execution_rejects_wrong_target():
    registry = make_registry()
    runtime = ToolboxRuntime(registry.toolbox_registry)
    authorization = CentralAuthorizationService(
        owner_id="owner-1",
        session_verifier=lambda token: {"id": "owner-1"} if token == "valid-session" else None,
        capability_registry=registry,
        permission_checker=lambda _owner, _permission: True,
    )
    engine = CentralExecutionEngine(
        authorization_service=authorization,
        adapters={
            "android": lambda **_kwargs: pytest.fail("Wrong target must not dispatch."),
            "python": lambda descriptor, arguments, owner_id: runtime.execute(
                descriptor["capability_id"], dict(arguments),
            ),
        },
    )

    outcome = engine.execute(
        "valid-session",
        "utility.calculator",
        {"expression": "1 + 1"},
        target="android",
    )

    assert outcome.status == "unsupported"


def test_toolbox_execution_requires_a_valid_owner_session():
    registry = make_registry()
    runtime = ToolboxRuntime(registry.toolbox_registry)
    authorization = CentralAuthorizationService(
        owner_id="owner-1",
        session_verifier=lambda _token: None,
        capability_registry=registry,
        permission_checker=lambda _owner, _permission: True,
    )
    engine = CentralExecutionEngine(
        authorization_service=authorization,
        adapters={
            "python": lambda descriptor, arguments, owner_id: runtime.execute(
                descriptor["capability_id"], dict(arguments),
            ),
        },
    )

    outcome = engine.execute(
        "invalid-session",
        "utility.calculator",
        {"expression": "1 + 1"},
        target="python",
    )

    assert outcome.status == "authorization_denied"


def test_request_orchestrator_loads_toolbox_into_live_catalogue():
    class Gateway:
        def ask(self, *_args, **_kwargs):
            return "conversation"

    brain = ActionBrain(providers=[("test", lambda _prompt, _history: json.dumps({
        "status": "not_action",
        "message": "ordinary conversation",
        "steps": [],
        "missing_fields": [],
    }))])
    orchestrator = RequestOrchestrator(gateway=Gateway(), action_brain=brain)

    assert orchestrator.capability_registry.get("utility.calculator")["source"] == "toolbox"
    assert orchestrator.capability_registry.get("system.date_today")["source"] == "toolbox"


def test_high_risk_toolbox_profile_requires_single_use_owner_approval(tmp_path):
    import json as json_module
    from pathlib import Path

    source = Path(__file__).parents[1] / "src" / "toolbox" / "packages" / "calculator" / "manifest.json"
    manifest = json_module.loads(source.read_text(encoding="utf-8"))
    manifest.update({
        "tool_id": "utility.test_approval",
        "name": "Approval Test",
        "risk": "high",
        "requires_approval": True,
    })
    package = tmp_path / "approval_tool"
    package.mkdir()
    (package / "manifest.json").write_text(json_module.dumps(manifest), encoding="utf-8")
    toolbox = ToolboxRegistry(str(tmp_path))
    toolbox.discover()
    registry = UnifiedCapabilityRegistry(
        builtin_registry=CapabilityRegistry(capabilities=()),
        toolbox_registry=toolbox,
    )
    authorization = CentralAuthorizationService(
        owner_id="owner-1",
        session_verifier=lambda token: {"id": "owner-1"} if token == "valid-session" else None,
        capability_registry=registry,
        permission_checker=lambda _owner, _permission: True,
    )

    with pytest.raises(CapabilityAuthorizationError):
        authorization.authorize_execution(
            "valid-session", "utility.test_approval", {"expression": "2 + 2"},
        )

    receipt = authorization.request_approval(
        "valid-session", "utility.test_approval", {"expression": "2 + 2"},
        owner_confirmed=True,
    )["approval_token"]
    allowed = authorization.authorize_execution(
        "valid-session", "utility.test_approval", {"expression": "2 + 2"}, receipt,
    )
    assert allowed["owner_id"] == "owner-1"

    with pytest.raises(CapabilityAuthorizationError):
        authorization.authorize_execution(
            "valid-session", "utility.test_approval", {"expression": "2 + 2"}, receipt,
        )


@pytest.mark.parametrize(
    ("risk", "requires_approval", "expected"),
    [
        ("low", False, False),
        ("medium", False, True),
        ("high", False, True),
        ("critical", False, True),
        ("unknown", False, True),
        ("low", True, True),
    ],
)
def test_central_authorization_approval_policy(risk, requires_approval, expected):
    assert CentralAuthorizationService._requires_approval({
        "risk": risk,
        "requires_approval": requires_approval,
    }) is expected


def test_runtime_never_imports_arbitrary_manifest_handler(tmp_path):
    import json as json_module
    from pathlib import Path

    source = Path(__file__).parents[1] / "src" / "toolbox" / "packages" / "calculator" / "manifest.json"
    manifest = json_module.loads(source.read_text(encoding="utf-8"))
    manifest.update({
        "tool_id": "utility.untrusted",
        "name": "Untrusted Tool",
        "handler": "os:system",
    })
    package = tmp_path / "untrusted"
    package.mkdir()
    (package / "manifest.json").write_text(json_module.dumps(manifest), encoding="utf-8")
    registry = ToolboxRegistry(str(tmp_path))
    registry.discover()
    runtime = ToolboxRuntime(registry)

    assert not runtime.supports("utility.untrusted")
    with pytest.raises(ValueError):
        runtime.execute("utility.untrusted", {"expression": "1 + 1"})


def test_chat_plan_validation_accepts_only_registered_allowlisted_toolbox_tools():
    validated = app_api._validate_chat_plan(
        None,
        [{
            "tool_id": "utility.calculator",
            "legacy_action": "",
            "arguments": {"expression": "4 * 5"},
        }],
    )

    assert validated == [{
        "tool_id": "utility.calculator",
        "target": "python",
        "arguments": {"expression": "4 * 5"},
        "source": "toolbox",
        "response_policy": "direct_result",
    }]

    with pytest.raises(ValueError):
        app_api._validate_chat_plan(
            None,
            [{
                "tool_id": "utility.untrusted",
                "arguments": {"expression": "4 * 5"},
            }],
        )
