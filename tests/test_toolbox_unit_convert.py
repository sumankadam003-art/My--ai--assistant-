import pytest

from src.toolbox.packages.unit_convert import unit_convert


@pytest.mark.parametrize(
    ("value", "source", "target", "expected"),
    [
        (1, "km", "m", 1000),
        (100, "cm", "m", 1),
        (1, "mi", "km", 1.609344),
        (1, "kg", "g", 1000),
        (1, "lb", "kg", 0.45359237),
        (0, "c", "f", 32),
        (32, "f", "c", 0),
        (273.15, "k", "c", 0),
        (5, "kilometre", "metre", 5000),
        (2, "kilometers", "meters", 2000),
        (100, "centimetres", "metres", 1),
        (1, "kilogram", "grams", 1000),
        (0, "Celsius", "Fahrenheit", 32),
        (32, "degrees Fahrenheit", "centigrade", 0),
        (273.15, "kelvin", "°C", 0),
    ],
)
def test_unit_converter_supported_conversions(value, source, target, expected):
    result = unit_convert.run({"value": value, "from_unit": source, "to_unit": target})
    assert result["result"] == pytest.approx(expected)
    assert result["from_unit"] == unit_convert._normalize_unit(source)
    assert result["to_unit"] == unit_convert._normalize_unit(target)


@pytest.mark.parametrize(
    "arguments",
    [
        {"value": True, "from_unit": "m", "to_unit": "km"},
        {"value": float("nan"), "from_unit": "m", "to_unit": "km"},
        {"value": 1, "from_unit": "m", "to_unit": "kg"},
        {"value": 1, "from_unit": "unknown", "to_unit": "m"},
        {"value": -300, "from_unit": "c", "to_unit": "k"},
    ],
)
def test_unit_converter_rejects_invalid_or_incompatible_inputs(arguments):
    with pytest.raises(ValueError):
        unit_convert.run(arguments)


def test_unit_converter_is_discovered_and_runs_through_trusted_runtime():
    from src.toolbox.registry import ToolboxRegistry
    from src.toolbox.runtime import ToolboxRuntime

    registry = ToolboxRegistry()
    registry.discover()
    runtime = ToolboxRuntime(registry)

    assert runtime.supports("utility.unit_convert")
    result = runtime.execute(
        "utility.unit_convert",
        {"value": 2, "from_unit": "km", "to_unit": "m"},
    )
    assert result["status"] == "completed"
    assert result["data"]["result"] == pytest.approx(2000)
    assert result["data"]["from_unit"] == "km"
    assert result["data"]["to_unit"] == "m"
