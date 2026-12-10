"""Offline unit conversion handler for the Toolbox package."""
import math


_LENGTH_TO_METERS = {
    "mm": 0.001,
    "cm": 0.01,
    "m": 1.0,
    "km": 1000.0,
    "in": 0.0254,
    "ft": 0.3048,
    "yd": 0.9144,
    "mi": 1609.344,
}
_MASS_TO_GRAMS = {
    "mg": 0.001,
    "g": 1.0,
    "kg": 1000.0,
    "oz": 28.349523125,
    "lb": 453.59237,
}
_TEMPERATURE_UNITS = {"c", "f", "k"}


def _convert_temperature(value, source, target):
    if source == "c":
        kelvin = value + 273.15
    elif source == "f":
        kelvin = (value - 32.0) * (5.0 / 9.0) + 273.15
    else:
        kelvin = value
    if kelvin < 0:
        raise ValueError("Temperature cannot be below absolute zero.")
    if target == "c":
        return kelvin - 273.15
    if target == "f":
        return (kelvin - 273.15) * (9.0 / 5.0) + 32.0
    return kelvin


def run(arguments):
    if not isinstance(arguments, dict):
        raise ValueError("Unit converter arguments must be an object.")
    value = arguments.get("value")
    source = arguments.get("from_unit")
    target = arguments.get("to_unit")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Value must be a finite number.")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Value must be a finite number.")
    if not isinstance(source, str) or not isinstance(target, str):
        raise ValueError("Source and target units must be strings.")
    source, target = source.strip().lower(), target.strip().lower()
    if not source or not target:
        raise ValueError("Source and target units are required.")

    if source in _TEMPERATURE_UNITS and target in _TEMPERATURE_UNITS:
        result = _convert_temperature(value, source, target)
    elif source in _LENGTH_TO_METERS and target in _LENGTH_TO_METERS:
        result = value * _LENGTH_TO_METERS[source] / _LENGTH_TO_METERS[target]
    elif source in _MASS_TO_GRAMS and target in _MASS_TO_GRAMS:
        result = value * _MASS_TO_GRAMS[source] / _MASS_TO_GRAMS[target]
    else:
        raise ValueError("Unsupported or incompatible units.")

    if not math.isfinite(result):
        raise ValueError("Conversion result is outside the supported range.")
    return {"result": result, "from_unit": source, "to_unit": target}
