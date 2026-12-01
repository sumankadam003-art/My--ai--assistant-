"""Provider-neutral vision interface and strict parser for screen observations.

No network client is included here. A concrete provider must be explicitly
configured by the owner; this module never uploads screenshots by itself.
"""
from typing import Protocol

try:
    from .screen_control import ScreenElement, ScreenObservation
except ImportError:
    from screen_control import ScreenElement, ScreenObservation


class VisionProvider(Protocol):
    def analyse(self, image_bytes, *, package_name, captured_at, screen_width, screen_height):
        """Return a mapping with screen_state and an elements list."""
        ...


class VisionUnavailableError(RuntimeError):
    pass


class UnconfiguredVisionProvider:
    """Safe default: vision is unavailable until a provider is deliberately configured."""

    def analyse(self, image_bytes, *, package_name, captured_at, screen_width, screen_height):
        raise VisionUnavailableError("No screen vision provider is configured.")


def parse_vision_observation(payload, *, package_name, captured_at, screen_width, screen_height):
    """Validate untrusted provider output and return a typed ScreenObservation."""
    if not isinstance(payload, dict):
        raise ValueError("Vision response must be an object")
    state = payload.get("screen_state", "unknown")
    raw_elements = payload.get("elements", [])
    if not isinstance(state, str) or len(state) > 120:
        raise ValueError("Invalid screen_state")
    if not isinstance(raw_elements, list) or len(raw_elements) > 200:
        raise ValueError("Invalid elements list")
    elements = []
    seen_ids = set()
    for item in raw_elements:
        if not isinstance(item, dict):
            raise ValueError("Each screen element must be an object")
        element = ScreenElement(
            element_id=item.get("element_id"),
            label=item.get("label", ""),
            bounds=tuple(item.get("bounds", ())),
            confidence=item.get("confidence"),
            control_type=item.get("control_type", "unknown"),
        )
        if element.element_id in seen_ids:
            raise ValueError("Duplicate element_id")
        if len(element.label) > 300 or len(element.control_type) > 60:
            raise ValueError("Vision element text is too long")
        seen_ids.add(element.element_id)
        elements.append(element)
    return ScreenObservation(
        package_name=package_name, captured_at=captured_at,
        screen_width=screen_width, screen_height=screen_height,
        elements=tuple(elements), screen_state=state,
    )
