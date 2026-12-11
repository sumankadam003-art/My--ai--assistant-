import unittest
from src.maintenance_session import MaintenanceSessionStore


class MaintenanceSessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.store = MaintenanceSessionStore(idle_timeout_seconds=600, clock=lambda: self.now)

    def test_issues_opaque_token_and_verifies_owner(self):
        issued = self.store.issue("owner-123")
        self.assertEqual(issued["expires_in"], 600)
        self.assertEqual(issued["token_type"], "Bearer")
        self.assertTrue(issued["access_token"])
        self.assertEqual(self.store.verify(issued["access_token"]), {"id": "owner-123"})

    def test_activity_refreshes_the_ten_minute_idle_window(self):
        issued = self.store.issue("owner-123")
        self.now += 590
        self.assertTrue(self.store.verify(issued["access_token"]))
        self.now += 590
        self.assertTrue(self.store.verify(issued["access_token"]))
        self.now += 599
        self.assertTrue(self.store.verify(issued["access_token"]))

    def test_session_expires_after_ten_minutes_without_activity(self):
        issued = self.store.issue("owner-123")
        self.now += 600
        self.assertIsNone(self.store.verify(issued["access_token"]))
        self.assertIsNone(self.store.verify(issued["access_token"]))

    def test_logout_revokes_session(self):
        issued = self.store.issue("owner-123")
        self.assertTrue(self.store.revoke(issued["access_token"]))
        self.assertFalse(self.store.revoke(issued["access_token"]))
        self.assertIsNone(self.store.verify(issued["access_token"]))

    def test_invalid_tokens_are_rejected(self):
        self.assertIsNone(self.store.verify(None))
        self.assertIsNone(self.store.verify(""))
        self.assertFalse(self.store.revoke("unknown-token"))

    def test_invalid_timeout_is_rejected(self):
        with self.assertRaises(ValueError):
            MaintenanceSessionStore(idle_timeout_seconds=0)


if __name__ == "__main__":
    unittest.main()
