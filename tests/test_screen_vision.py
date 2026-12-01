import unittest

from src.app_connectors.vision import (
    UnconfiguredVisionProvider, VisionUnavailableError, parse_vision_observation,
)


class VisionParsingTests(unittest.TestCase):
    def test_parses_valid_structured_output(self):
        observation = parse_vision_observation(
            {"screen_state": "castle", "elements": [{
                "element_id": "shield", "label": "Shield",
                "bounds": [10, 20, 100, 120], "confidence": 0.95,
                "control_type": "button",
            }]},
            package_name="com.example.game", captured_at=100.0,
            screen_width=1080, screen_height=2400,
        )
        self.assertEqual(observation.screen_state, "castle")
        self.assertEqual(observation.elements[0].element_id, "shield")

    def test_rejects_duplicate_element_ids(self):
        item = {"element_id": "same", "label": "x", "bounds": [0, 0, 5, 5], "confidence": 0.9}
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parse_vision_observation(
                {"elements": [item, item]}, package_name="com.example.game",
                captured_at=100.0, screen_width=10, screen_height=10,
            )

    def test_rejects_bounds_outside_screen(self):
        with self.assertRaisesRegex(ValueError, "exceed screen"):
            parse_vision_observation(
                {"elements": [{"element_id": "x", "label": "x", "bounds": [0, 0, 11, 5], "confidence": 0.9}]},
                package_name="com.example.game", captured_at=100.0,
                screen_width=10, screen_height=10,
            )

    def test_unconfigured_provider_fails_closed(self):
        with self.assertRaises(VisionUnavailableError):
            UnconfiguredVisionProvider().analyse(
                b"image", package_name="com.example.game", captured_at=100.0,
                screen_width=10, screen_height=10,
            )


if __name__ == "__main__":
    unittest.main()