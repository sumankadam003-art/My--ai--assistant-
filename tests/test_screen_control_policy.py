import unittest

from src.app_connectors.screen_control import (
    ActionRisk, ScreenAction, ScreenActionPolicy, ScreenActionProposal,
    ScreenElement, ScreenObservation,
)


class ScreenControlPolicyTests(unittest.TestCase):
    def setUp(self):
        self.observation = ScreenObservation(
            package_name="com.example.game", captured_at=100.0,
            screen_width=1080, screen_height=2400,
            elements=(ScreenElement("shield", "Shield", (100, 200, 300, 400), 0.99, "button"),),
            screen_state="castle",
        )
        self.policy = ScreenActionPolicy({"com.example.game"})
        self.proposal = ScreenActionProposal(
            package_name="com.example.game", action=ScreenAction.TAP,
            risk=ActionRisk.LOW, expected_result="shield menu opens",
            observation_captured_at=100.0, x=200, y=300, element_id="shield",
        )

    def test_allows_fresh_allowlisted_observed_tap(self):
        result = self.policy.evaluate(self.observation, self.proposal, now=101.0)
        self.assertTrue(result.allowed)

    def test_rejects_unapproved_medium_risk_action(self):
        proposal = ScreenActionProposal(
            package_name="com.example.game", action=ScreenAction.BACK,
            risk=ActionRisk.MEDIUM, expected_result="return to castle",
            observation_captured_at=100.0,
        )
        result = self.policy.evaluate(self.observation, proposal, now=101.0)
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "owner_approval_required")

    def test_rejects_wrong_app(self):
        result = self.policy.evaluate(self.observation, self.proposal, now=101.0)
        wrong = ScreenActionProposal(
            package_name="com.other.app", action=ScreenAction.TAP,
            risk=ActionRisk.LOW, expected_result="open",
            observation_captured_at=100.0, x=200, y=300, element_id="shield",
        )
        result = self.policy.evaluate(self.observation, wrong, now=101.0)
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "app_mismatch")

    def test_rejects_stale_observation(self):
        result = self.policy.evaluate(self.observation, self.proposal, now=104.0)
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "stale_observation")

    def test_rejects_out_of_bounds_coordinates(self):
        proposal = ScreenActionProposal(
            package_name="com.example.game", action=ScreenAction.TAP,
            risk=ActionRisk.LOW, expected_result="open",
            observation_captured_at=100.0, x=2000, y=300, element_id="shield",
        )
        result = self.policy.evaluate(self.observation, proposal, now=101.0)
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "coordinate_out_of_bounds")

    def test_rejects_unobserved_tap_target(self):
        proposal = ScreenActionProposal(
            package_name="com.example.game", action=ScreenAction.TAP,
            risk=ActionRisk.LOW, expected_result="open",
            observation_captured_at=100.0, x=200, y=300,
        )
        result = self.policy.evaluate(self.observation, proposal, now=101.0)
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "tap_requires_observed_element")

    def test_requires_approval_when_medium_risk_is_approved(self):
        proposal = ScreenActionProposal(
            package_name="com.example.game", action=ScreenAction.BACK,
            risk=ActionRisk.MEDIUM, expected_result="return",
            observation_captured_at=100.0,
        )
        result = self.policy.evaluate(self.observation, proposal, owner_approved=True, now=101.0)
        self.assertTrue(result.allowed)


if __name__ == "__main__":
    unittest.main()