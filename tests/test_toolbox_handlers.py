import re
from datetime import date

import pytest

from src.toolbox.packages.calculator import calculator
from src.toolbox.packages.date_today import date_today


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2 + 3", 5),
        ("10 - 4", 6),
        ("6 * 7", 42),
        ("20 / 4", 5),
        ("17 // 3", 5),
        ("17 % 3", 2),
        ("2 ** 5", 32),
        ("-(3 + 2)", -5),
        ("2 ** -2", 0.25),
    ],
)
def test_calculator_valid_arithmetic(expression, expected):
    assert calculator.run({"expression": expression})["result"] == expected


@pytest.mark.parametrize(
    "expression",
    [
        "",
        " ",
        "1 / 0",
        "2 ** 101",
        "import os",
        "__import__('os')",
        "open('/etc/passwd')",
        "1 + True",
        "x + 1",
        "1.0e309",
    ],
)
def test_calculator_rejects_invalid_or_unsafe_expressions(expression):
    with pytest.raises(ValueError):
        calculator.run({"expression": expression})


def test_calculator_rejects_non_object_arguments():
    with pytest.raises(ValueError):
        calculator.run("2 + 2")


def test_calculator_rejects_oversized_expression():
    with pytest.raises(ValueError):
        calculator.run({"expression": "1" * 257})


def test_date_today_returns_local_iso_date_and_timezone():
    result = date_today.run()

    assert set(result) == {"iso_date", "timezone"}
    assert result["iso_date"] == date.today().isoformat()
    assert isinstance(result["timezone"], str)
    assert result["timezone"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", result["iso_date"])


def test_date_today_accepts_empty_arguments():
    result = date_today.run({})
    assert "iso_date" in result
    assert "timezone" in result
