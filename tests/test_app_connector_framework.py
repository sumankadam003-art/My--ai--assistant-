import unittest

from src.app_connectors import (
    AppCapability,
    AppConnectorRegistry,
    ConnectorExecution,
)


class FakeConnector:
    app_id = "demo"
    display_name = "Demo App"

    def __init__(self):
        self.connected = False
        self.calls = []

    def capabilities(self):
        return [
            AppCapability(
                "demo.read",
                "Read demo state",
                required_permissions=("demo.read",),
                requires_approval=False,
                input_schema={"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"], "additionalProperties": False},
            ),
            AppCapability(
                "demo.change",
                "Change demo state",
                required_permissions=("demo.write",),
                requires_approval=True,
            ),
        ]

    def connect(self):
        self.connected = True
        return True

    def disconnect(self):
        self.connected = False

    def is_connected(self):
        return self.connected

    def execute(self, capability_id, arguments):
        self.calls.append((capability_id, dict(arguments)))
        return ConnectorExecution(
            True, "completed", "State read and checked.", verification="verified"
        )


class AppConnectorFrameworkTests(unittest.TestCase):
    def setUp(self):
        self.connector = FakeConnector()
        self.registry = AppConnectorRegistry(
            permission_checker=lambda actor, permission: permission == "demo.read"
        )
        self.registry.register(self.connector)

    def test_connector_is_registered_and_capabilities_discovered(self):
        apps = self.registry.list_apps()
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["app_id"], "demo")
        self.assertEqual(apps[0]["capabilities"][0]["input_schema"]["required"], ["key"])
        self.assertEqual(
            [item["capability_id"] for item in apps[0]["capabilities"]],
            ["demo.read", "demo.change"],
        )

    def test_execution_requires_connection(self):
        result = self.registry.execute("demo", "demo.read")
        self.assertEqual(result.status, "not_connected")
        self.assertEqual(self.connector.calls, [])

    def test_connection_then_permitted_verified_execution(self):
        self.assertTrue(self.registry.connect("demo").ok)
        result = self.registry.execute("demo", "demo.read", {"key": "value"})
        self.assertTrue(result.ok)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.verification, "verified")
        self.assertEqual(self.connector.calls, [("demo.read", {"key": "value"})])

    def test_declared_input_schema_is_enforced_by_connector_registry(self):
        self.registry.connect("demo")
        result = self.registry.execute("demo", "demo.read", {"unexpected": "value"})
        self.assertEqual(result.status, "invalid_arguments")
        self.assertEqual(self.connector.calls, [])
    def test_permission_is_fail_closed(self):
        self.registry.connect("demo")
        result = self.registry.execute("demo", "demo.change", approved=True)
        self.assertEqual(result.status, "permission_denied")
        self.assertEqual(self.connector.calls, [])

    def test_owner_approval_is_required(self):
        registry = AppConnectorRegistry(permission_checker=lambda actor, permission: True)
        connector = FakeConnector()
        registry.register(connector)
        registry.connect("demo")
        result = registry.execute("demo", "demo.change")
        self.assertEqual(result.status, "approval_required")
        self.assertEqual(connector.calls, [])

    def test_unknown_capability_is_rejected(self):
        self.registry.connect("demo")
        result = self.registry.execute("demo", "demo.delete", approved=True)
        self.assertEqual(result.status, "unsupported")

    def test_invalid_connector_cannot_claim_unverified_completion(self):
        with self.assertRaises(ValueError):
            ConnectorExecution(True, "completed", "Maybe done", "not_performed")

    def test_duplicate_connector_is_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.register(FakeConnector())

    def test_disconnect_blocks_future_execution(self):
        self.registry.connect("demo")
        self.assertTrue(self.registry.disconnect("demo").ok)
        result = self.registry.execute("demo", "demo.read")
        self.assertEqual(result.status, "not_connected")


if __name__ == "__main__":
    unittest.main()
