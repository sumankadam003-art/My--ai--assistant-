import json

import pytest

from src.toolbox.registry import ToolboxError, ToolboxRegistry


def _manifest(tool_id="utility.example"):
    return {
        "schema_version": 1,
        "tool_id": tool_id,
        "name": "Example Tool",
        "description": "A test-only tool profile.",
        "category": "utility",
        "version": "1.0.0",
        "handler": "example:run",
        "execution_target": "python",
        "required_permissions": [],
        "risk": "low",
        "requires_approval": False,
        "read_only": True,
        "reversible": True,
        "idempotent": True,
        "timeout_seconds": 3,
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
        "response_policy": "summary",
    }


def _write_package(root, package, manifest):
    directory = root / package
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory


def test_discovers_valid_profile_without_loading_handler(tmp_path):
    _write_package(tmp_path, "example", _manifest())
    registry = ToolboxRegistry(str(tmp_path))

    profiles = registry.discover()

    assert len(profiles) == 1
    assert profiles[0]["tool_id"] == "utility.example"
    assert profiles[0]["source"] == "toolbox"
    assert registry.get("utility.example").handler == "example:run"
    assert registry.get("utility.example").response_policy == "summary"
    assert registry.list_errors() == []


def test_rejects_unknown_manifest_fields(tmp_path):
    manifest = _manifest()
    manifest["unexpected"] = True
    _write_package(tmp_path, "bad", manifest)
    registry = ToolboxRegistry(str(tmp_path))

    assert registry.discover() == []
    assert registry.list_errors()[0]["package"] == "bad"


@pytest.mark.parametrize("risk", ["medium", "high", "critical"])
def test_medium_and_higher_risk_tools_must_require_approval(tmp_path, risk):
    manifest = _manifest()
    manifest["risk"] = risk
    manifest["requires_approval"] = False
    _write_package(tmp_path, "unsafe", manifest)
    registry = ToolboxRegistry(str(tmp_path))

    assert registry.discover() == []
    assert "must require owner approval" in registry.list_errors()[0]["error"]


def test_duplicate_tool_ids_disable_both_profiles(tmp_path):
    _write_package(tmp_path, "first", _manifest())
    _write_package(tmp_path, "second", _manifest())
    registry = ToolboxRegistry(str(tmp_path))

    assert registry.discover() == []
    assert len(registry.list_errors()) == 1
    assert "Duplicate tool ID" in registry.list_errors()[0]["error"]


def test_missing_package_directory_is_an_empty_toolbox(tmp_path):
    registry = ToolboxRegistry(str(tmp_path / "not-created"))

    assert registry.discover() == []
    assert registry.list_errors() == []


def test_unknown_profile_lookup_fails_closed(tmp_path):
    registry = ToolboxRegistry(str(tmp_path))

    with pytest.raises(ToolboxError):
        registry.get("utility.missing")


def test_manifest_duplicate_json_keys_are_rejected(tmp_path):
    directory = tmp_path / "duplicate"
    directory.mkdir()
    (directory / "manifest.json").write_text(
        '{"schema_version": 1, "schema_version": 1}', encoding="utf-8"
    )
    registry = ToolboxRegistry(str(tmp_path))

    assert registry.discover() == []
    assert "duplicate JSON key" in registry.list_errors()[0]["error"]
