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
    ],
)
def test_unit_converter_supported_conversions(value, source, target, expected):
    result = unit_convert.run({"value": value, "from_unit": source, "to_unit": target})
    assert result["result"] == pytest.approx(expected)
    assert result["from_unit"] == source
    assert result["to_unit"] == target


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
