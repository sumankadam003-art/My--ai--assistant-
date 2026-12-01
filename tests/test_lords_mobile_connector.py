import json
import unittest
from datetime import datetime, timedelta, timezone

from src.app_connectors import AppConnectorRegistry
from src.lords_mobile.connector import LordsMobileConnector
from src.lords_mobile.renewal import ActivationAttempt, GameShieldState, ShieldItem


class FakeGameAdapter:
    def __init__(self):
        self.state = GameShieldState(
            True,
            datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc),
            (ShieldItem("8h", 28800, 2),),
        )
        self.activated = []

    def read_state(self):
        return self.state

    def activate_shield(self, item_id):
        self.activated.append(item_id)
        self.state = GameShieldState(
            True,
            self.state.expires_at + timedelta(hours=8),
            self.state.inventory,
        )
        return ActivationAttempt(True, "Activation tap accepted.")


class LordsMobileConnectorTests(unittest.TestCase):
    def setUp(self):
        self.game = FakeGameAdapter()
        self.connector = LordsMobileConnector(self.game)
        self.registry = AppConnectorRegistry(
            permission_checker=lambda actor, permission: permission in {
                "game.lords_mobile.read",
                "game.lords_mobile.activate",
            }
        )
        self.registry.register(self.connector)

    def test_capabilities_are_discovered_by_shared_registry(self):
        app = self.registry.list_apps()[0]
        self.assertEqual(app["app_id"], "lords_mobile")
        self.assertEqual(
            {item["capability_id"] for item in app["capabilities"]},
            {self.connector.READ_STATE, self.connector.ACTIVATE_SHIELD},
        )

    def test_connection_requires_successful_game_state_read(self):
        self.assertTrue(self.registry.connect("lords_mobile").ok)
        self.assertTrue(self.connector.is_connected())

    def test_shared_registry_can_read_verified_game_state(self):
        self.registry.connect("lords_mobile")
        result = self.registry.execute(
            "lords_mobile", self.connector.READ_STATE, actor="owner"
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.verification, "verified")
        self.assertEqual(json.loads(result.message)["inventory"][0]["item_id"], "8h")

    def test_activation_requires_owner_approval(self):
        self.registry.connect("lords_mobile")
        result = self.registry.execute(
            "lords_mobile", self.connector.ACTIVATE_SHIELD,
            {"item_id": "8h"}, actor="owner",
        )
        self.assertEqual(result.status, "approval_required")
        self.assertEqual(self.game.activated, [])

    def test_accepted_tap_is_never_reported_as_verified_completion(self):
        self.registry.connect("lords_mobile")
        result = self.registry.execute(
            "lords_mobile", self.connector.ACTIVATE_SHIELD,
            {"item_id": "8h"}, actor="owner", approved=True,
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.status, "unverified")
        self.assertEqual(result.verification, "not_performed")
        self.assertEqual(self.game.activated, ["8h"])

    def test_disconnect_blocks_adapter_calls_through_registry(self):
        self.registry.connect("lords_mobile")
        self.registry.disconnect("lords_mobile")
        result = self.registry.execute(
            "lords_mobile", self.connector.READ_STATE, actor="owner"
        )
        self.assertEqual(result.status, "not_connected")


if __name__ == "__main__":
    unittest.main()
