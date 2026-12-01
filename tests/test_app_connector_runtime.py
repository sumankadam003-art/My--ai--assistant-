import unittest

from src.app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime
from src.app_connectors.screen_control import (
    ActionRisk, ScreenAction, ScreenActionPolicy, ScreenActionProposal,
    ScreenElement, ScreenObservation,
)
from src.app_connectors.vision import UnconfiguredVisionProvider, VisionUnavailableError


class ScreenPolicyHardeningTests(unittest.TestCase):
    def setUp(self):
        self.observation = ScreenObservation(
            package_name="com.example.app", captured_at=100.0,
            screen_width=100, screen_height=200,
            elements=(ScreenElement("button", "OK", (10, 20, 50, 60), .99),),
        )
        self.policy = ScreenActionPolicy({"com.example.app"})
    def proposal(self, x=20, y=30):
        return ScreenActionProposal(
            package_name="com.example.app", action=ScreenAction.TAP,
            risk=ActionRisk.LOW, expected_result="button opens",
            observation_captured_at=100.0, x=x, y=y, element_id="button",
        )
    def test_tap_must_be_inside_observed_element(self):
        result = self.policy.evaluate(self.observation, self.proposal(70, 30), now=101)
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "tap_outside_observed_element")
    def test_tap_inside_observed_element_is_allowed(self):
        self.assertTrue(self.policy.evaluate(self.observation, self.proposal(), now=101).allowed)
    def test_rejects_nan_clock(self):
        result = self.policy.evaluate(self.observation, self.proposal(), now=float("nan"))
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "invalid_current_time")
    def test_rejects_non_enum_action(self):
        with self.assertRaises(TypeError):
            ScreenActionProposal(
                package_name="com.example.app", action="tap", risk=ActionRisk.LOW,
                expected_result="open", observation_captured_at=100, x=20, y=30,
                element_id="button",
            )


class ScreenRuntimeTests(unittest.TestCase):
    def test_screen_runtime_requires_allowlisted_package_before_vision(self):
        runtime = ScreenUnderstandingRuntime(allowed_packages={"com.example.app"})
        with self.assertRaisesRegex(ValueError, "not on Neha's screen-control allowlist"):
            runtime.analyse(b"image", package_name="com.other.app",
                            captured_at=100, screen_width=100, screen_height=200)

    def test_screen_runtime_fails_closed_without_vision_provider(self):
        runtime = ScreenUnderstandingRuntime(allowed_packages={"com.example.app"})
        with self.assertRaises(VisionUnavailableError):
            runtime.analyse(b"image", package_name="com.example.app",
                            captured_at=100, screen_width=100, screen_height=200)
    def test_screen_runtime_requires_allowed_app_for_execution_policy(self):
        runtime = ScreenUnderstandingRuntime()
        observation = ScreenObservation("com.example.app", 100, 100, 200)
        proposal = ScreenActionProposal(
            "com.example.app", ScreenAction.BACK, ActionRisk.MEDIUM,
            "go back", 100,
        )
        result = runtime.evaluate(observation, proposal, now=101)
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "no_allowed_apps_configured")


if __name__ == "__main__":
    unittest.main()
