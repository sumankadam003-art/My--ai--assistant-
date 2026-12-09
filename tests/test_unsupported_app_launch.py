import unittest

from src.request_orchestrator import unsupported_app_launch_message


class UnsupportedAppLaunchTests(unittest.TestCase):
    def test_tiktok_app_is_rejected_before_conversation_fallback(self):
        message = unsupported_app_launch_message("Open TikTok app")
        self.assertIn("supported launch integration", message)
        self.assertIn("TikTok", message)
        self.assertIn("No launch was attempted", message)

    def test_ludo_app_is_rejected_before_conversation_fallback(self):
        message = unsupported_app_launch_message("Please launch Ludo app.")
        self.assertIn("Ludo", message)
        self.assertIn("No launch was attempted", message)

    def test_supported_app_names_are_not_rejected(self):
        for name in ("YouTube", "Google", "Gmail", "Maps", "Google Maps", "Instagram"):
            with self.subTest(name=name):
                self.assertIsNone(unsupported_app_launch_message(f"Open {name} app"))

    def test_generic_app_request_is_not_misclassified(self):
        self.assertIsNone(
            unsupported_app_launch_message("Open an app that is not installed on my phone")
        )

    def test_non_launch_conversation_is_not_misclassified(self):
        self.assertIsNone(unsupported_app_launch_message("Tell me about TikTok app"))


if __name__ == "__main__":
    unittest.main()
