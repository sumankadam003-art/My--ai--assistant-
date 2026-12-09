import json
import time

import pytest

from src.control_plane.adapter_runner import (
    AdapterCapacityError,
    AdapterTimeoutError,
    BoundedAdapterRunner,
)
from src.control_plane.execution import CentralExecutionEngine
from src.control_plane.execution_journal import PersistentExecutionJournal
from src.toolbox.registry import ToolboxRegistry
from src.toolbox.runtime import ToolboxRuntime


def _profile(root, *, tool_id="utility.test_tool", read_only=True, timeout=2):
    package = root / "test_tool"
    package.mkdir()
    manifest = {
        "schema_version": 1,
        "tool_id": tool_id,
        "name": "Test Tool",
        "description": "A test tool.",
        "category": "test",
        "version": "1.0.0",
        "handler": "test_tool:run",
        "execution_target": "python",
        "required_permissions": [],
        "risk": "low",
        "requires_approval": False,
        "read_only": read_only,
        "reversible": True,
        "idempotent": True,
        "timeout_seconds": timeout,
        "response_policy": "summary",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {"result": {"type": "string"}},
            "required": ["result"],
            "additionalProperties": False,
        },
    }
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    registry = ToolboxRegistry(str(root))
    registry.discover()
    return registry


def test_explicit_handler_registration_supports_future_tool_packages(tmp_path):
    registry = _profile(tmp_path)
    runtime = ToolboxRuntime(registry)
    runtime.register_handler(
        "utility.test_tool", "test_tool:run",
        lambda _arguments: {"result": "registered"},
    )

    assert runtime.supports("utility.test_tool")
    assert runtime.execute("utility.test_tool", {})["data"] == {"result": "registered"}


class _RegistryValidator:
    def validate_toolbox_arguments(self, _tool_id, _arguments):
        return None


class _Authorization:
    capability_registry = _RegistryValidator()

    def __init__(self, descriptor):
        self.descriptor = descriptor

    def authorize_execution(self, _token, _tool_id, _arguments, _approval):
        return {"descriptor": self.descriptor, "owner_id": "owner-1"}


def _engine(adapter, *, read_only=True, timeout=2):
    descriptor = {
        "source": "toolbox",
        "capability_id": "utility.test_tool",
        "execution_target": "python",
        "read_only": read_only,
        "timeout_seconds": timeout,
    }
    return CentralExecutionEngine(
        authorization_service=_Authorization(descriptor),
        adapters={"python": adapter},
    )


def test_timeout_returns_uncertain_and_never_claims_success():
    engine = _engine(
        lambda **_kwargs: (time.sleep(1.2) or {
            "status": "completed", "message": "done", "data": {"result": "done"}
        }),
        timeout=1,
    )

    outcome = engine.execute("session", "utility.test_tool", {}, target="python")

    assert outcome.status == "timed_out"
    assert outcome.data["execution_state"] == "uncertain"
    assert outcome.data["retry_safe"] is False


def test_read_only_tool_is_verified_after_validated_result():
    engine = _engine(
        lambda **_kwargs: {
            "status": "completed", "message": "done", "data": {"result": "42"}
        },
        read_only=True,
    )

    outcome = engine.execute("session", "utility.test_tool", {}, target="python")

    assert outcome.status == "completed"
    assert outcome.data["verification"] == "verified"


def test_state_changing_tool_cannot_claim_success_without_verification():
    engine = _engine(
        lambda **_kwargs: {
            "status": "completed", "message": "done", "data": {"result": "sent"}
        },
        read_only=False,
    )

    outcome = engine.execute("session", "utility.test_tool", {}, target="python")

    assert outcome.status == "unverified"
    assert outcome.data["verification"] == "unverified"


def test_state_changing_tool_can_complete_only_with_explicit_verification():
    engine = _engine(
        lambda **_kwargs: {
            "status": "completed", "message": "done",
            "data": {"result": "sent", "verification": "verified"},
        },
        read_only=False,
    )

    outcome = engine.execute("session", "utility.test_tool", {}, target="python")

    assert outcome.status == "completed"
    assert outcome.data["verification"] == "verified"


def test_timed_out_worker_occupies_capacity_until_it_really_exits():
    runner = BoundedAdapterRunner(max_workers=1)
    with pytest.raises(AdapterTimeoutError):
        runner.run(lambda: time.sleep(0.3), timeout_seconds=0.1)
    with pytest.raises(AdapterCapacityError):
        runner.run(lambda: "second", timeout_seconds=0.1)
    time.sleep(0.25)
    assert runner.run(lambda: "available", timeout_seconds=0.5) == "available"


def test_restart_marks_interrupted_execution_uncertain_without_retry(tmp_path):
    path = tmp_path / "journal.json"
    journal = PersistentExecutionJournal(str(path))
    journal.record("owner-1", "task-1", "planned", action="utility.test_tool")
    journal.record("owner-1", "task-1", "approved", action="utility.test_tool")
    journal.record("owner-1", "task-1", "started", action="utility.test_tool")

    recovered = PersistentExecutionJournal(str(path))

    events = recovered.list_for_owner("owner-1")
    assert events[-1]["status"] == "uncertain"
    assert events[-1]["verification"] == "unverified"
