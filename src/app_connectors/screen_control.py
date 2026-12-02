"""Typed, app-independent contracts for AI-assisted Android screen control.

Vision output is untrusted input. This module validates observations and action
proposals before any platform-specific accessibility bridge can execute them.
It deliberately does not capture screens or perform Android actions.
"""
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple
import math
import time


class ScreenAction(str, Enum):
    TAP = "tap"
    LONG_PRESS = "long_press"
    SWIPE = "swipe"
    SCROLL = "scroll"
    BACK = "back"
    TYPE_TEXT = "type_text"


class ActionRisk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True)
class ScreenElement:
    element_id: str
    label: str
    bounds: Tuple[int, int, int, int]
    confidence: float
    control_type: str = "unknown"

    def __post_init__(self):
        if not isinstance(self.element_id, str) or not self.element_id.strip():
            raise ValueError("element_id is required")
        if not isinstance(self.label, str):
            raise TypeError("label must be text")
        if not isinstance(self.bounds, (tuple, list)) or len(self.bounds) != 4 or any(type(v) is not int for v in self.bounds):
            raise ValueError("bounds must be four integer coordinates")
        left, top, right, bottom = self.bounds
        if left < 0 or top < 0 or right <= left or bottom <= top:
            raise ValueError("element bounds are invalid")
        if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)) or not math.isfinite(self.confidence) or not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError("confidence must be a finite number between 0 and 1")
        object.__setattr__(self, "bounds", tuple(self.bounds))


@dataclass(frozen=True)
class ScreenObservation:
    package_name: str
    captured_at: float
    screen_width: int
    screen_height: int
    elements: Tuple[ScreenElement, ...] = ()
    screen_state: str = "unknown"

    def __post_init__(self):
        if not isinstance(self.package_name, str) or not self.package_name.strip():
            raise ValueError("package_name is required")
        if type(self.screen_width) is not int or type(self.screen_height) is not int or self.screen_width <= 0 or self.screen_height <= 0:
            raise ValueError("screen dimensions must be positive integers")
        if isinstance(self.captured_at, bool) or not isinstance(self.captured_at, (int, float)) or not math.isfinite(self.captured_at) or self.captured_at <= 0:
            raise ValueError("captured_at must be a finite positive timestamp")
        if not isinstance(self.elements, (tuple, list)) or any(not isinstance(item, ScreenElement) for item in self.elements):
            raise TypeError("elements must contain ScreenElement values")
        object.__setattr__(self, "elements", tuple(self.elements))
        for element in self.elements:
            left, top, right, bottom = element.bounds
            if right > self.screen_width or bottom > self.screen_height:
                raise ValueError("element bounds exceed screen dimensions")


@dataclass(frozen=True)
class ScreenActionProposal:
    package_name: str
    action: ScreenAction
    risk: ActionRisk
    expected_result: str
    observation_captured_at: float
    x: Optional[int] = None
    y: Optional[int] = None
    end_x: Optional[int] = None
    end_y: Optional[int] = None
    text: Optional[str] = None
    element_id: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.package_name, str) or not self.package_name.strip():
            raise ValueError("package_name is required")
        if not isinstance(self.expected_result, str) or not self.expected_result.strip():
            raise ValueError("expected_result is required")
        if not isinstance(self.action, ScreenAction) or not isinstance(self.risk, ActionRisk):
            raise TypeError("action and risk must use their declared enums")
        if isinstance(self.observation_captured_at, bool) or not isinstance(self.observation_captured_at, (int, float)) or not math.isfinite(self.observation_captured_at):
            raise ValueError("observation_captured_at must be a finite timestamp")
        if self.action in (ScreenAction.TAP, ScreenAction.LONG_PRESS, ScreenAction.SWIPE, ScreenAction.SCROLL):
            if type(self.x) is not int or type(self.y) is not int:
                raise ValueError("coordinate action requires integer x and y")
        if self.action == ScreenAction.SWIPE:
            if type(self.end_x) is not int or type(self.end_y) is not int:
                raise ValueError("swipe requires end coordinates")
        if self.action == ScreenAction.TYPE_TEXT:
            if not isinstance(self.text, str) or not self.text:
                raise ValueError("type_text requires non-empty text")
            if len(self.text) > 2000:
                raise ValueError("text input is too long")


@dataclass(frozen=True)
class ScreenPolicyResult:
    allowed: bool
    reason: str


class ScreenActionPolicy:
    """Fail-closed policy gate; it never executes an action itself."""

    def __init__(self, allowed_packages, max_observation_age_seconds=2.0,
                 minimum_confidence=0.80):
        self.allowed_packages = frozenset(allowed_packages)
        self.max_observation_age_seconds = float(max_observation_age_seconds)
        self.minimum_confidence = float(minimum_confidence)
        if not self.allowed_packages:
            raise ValueError("At least one allowed package is required")
        if self.max_observation_age_seconds <= 0:
            raise ValueError("Observation age limit must be positive")
        if not 0.0 <= self.minimum_confidence <= 1.0:
            raise ValueError("minimum_confidence must be between 0 and 1")

    def evaluate(self, observation, proposal, *, owner_approved=False, now=None):
        if not isinstance(observation, ScreenObservation) or not isinstance(proposal, ScreenActionProposal):
            return ScreenPolicyResult(False, "invalid_observation_or_proposal")
        try:
            current_time = time.time() if now is None else float(now)
        except (TypeError, ValueError):
            return ScreenPolicyResult(False, "invalid_current_time")
        if not math.isfinite(current_time):
            return ScreenPolicyResult(False, "invalid_current_time")
        if observation.package_name not in self.allowed_packages:
            return ScreenPolicyResult(False, "app_not_allowlisted")
        if proposal.package_name != observation.package_name:
            return ScreenPolicyResult(False, "app_mismatch")
        if proposal.observation_captured_at != observation.captured_at:
            return ScreenPolicyResult(False, "observation_mismatch")
        age = current_time - observation.captured_at
        if age < 0 or age > self.max_observation_age_seconds:
            return ScreenPolicyResult(False, "stale_observation")
        if proposal.action in (ScreenAction.TAP, ScreenAction.LONG_PRESS, ScreenAction.SWIPE, ScreenAction.SCROLL):
            if not (0 <= proposal.x < observation.screen_width and 0 <= proposal.y < observation.screen_height):
                return ScreenPolicyResult(False, "coordinate_out_of_bounds")
        if proposal.action == ScreenAction.SWIPE:
            if not (0 <= proposal.end_x < observation.screen_width and 0 <= proposal.end_y < observation.screen_height):
                return ScreenPolicyResult(False, "coordinate_out_of_bounds")
        if proposal.element_id:
            element = next((item for item in observation.elements if item.element_id == proposal.element_id), None)
            if element is None:
                return ScreenPolicyResult(False, "element_not_in_observation")
            if element.confidence < self.minimum_confidence:
                return ScreenPolicyResult(False, "low_element_confidence")
            if proposal.action in (ScreenAction.TAP, ScreenAction.LONG_PRESS):
                left, top, right, bottom = element.bounds
                if not (left <= proposal.x < right and top <= proposal.y < bottom):
                    return ScreenPolicyResult(False, "tap_outside_observed_element")
        elif proposal.action in (ScreenAction.TAP, ScreenAction.LONG_PRESS):
            return ScreenPolicyResult(False, "tap_requires_observed_element")
        if proposal.risk in (ActionRisk.MEDIUM, ActionRisk.HIGH) and owner_approved is not True:
            return ScreenPolicyResult(False, "owner_approval_required")
        return ScreenPolicyResult(True, "allowed")
