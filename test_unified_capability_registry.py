import unittest

from src.app_connectors.framework import AppCapability, AppConnectorRegistry
from src.control_plane.capabilities import UnifiedCapabilityRegistry
from src.capability_registry import CapabilityRegistry


class Connector:
    app_id = "calendar"
    display_name = "Calendar"

    def capabilities(self):
        return [
            AppCapability(
                "events.read", "Read calendar events",
                required_permissions=("calendar.read",),
                requires_approval=False,
                input_schema={"type": "object", "properties": {"limit": {"type": "integer"}}, "required": ["limit"], "additionalProperties": False},
            ),
            AppCapability(
                "events.create", "Create a calendar event",
                required_permissions=("calendar.write",),
                requires_approval=True,
            ),
        ]

    def connect(self):
        return True

    def disconnect(self):
        return None

    def is_connected(self):
        return False

    def execute(self, capability_id, arguments):
        raise AssertionError("Catalogue discovery must never execute handlers.")


class UnifiedCapabilityRegistryTests(unittest.TestCase):
    def setUp(self):
        self.connectors = AppConnectorRegistry()
        self.connectors.register(Connector())
        self.registry = UnifiedCapabilityRegistry(
            builtin_registry=CapabilityRegistry(),
            connector_registry=self.connectors,
        )

    def test_lists_builtin_and_connector_capabilities_together(self):
        items = self.registry.list_capabilities()
        by_id = {item["capability_id"]: item for item in items}
        self.assertIn("device.battery", by_id)
        self.assertIn("app.calendar.events.read", by_id)
        self.assertIn("app.calendar.events.create", by_id)
        self.assertEqual(by_id["app.calendar.events.read"]["source"], "app_connector")

    def test_connector_security_metadata_is_preserved(self):
        by_id = {item["capability_id"]: item for item in self.registry.list_capabilities()}
        read = by_id["app.calendar.events.read"]
        create = by_id["app.calendar.events.create"]
        self.assertEqual(read["required_permissions"], ["calendar.read"])
        self.assertEqual(read["input_schema"]["required"], ["limit"])
        self.assertFalse(read["requires_approval"])
        self.assertEqual(create["required_permissions"], ["calendar.write"])
        self.assertTrue(create["requires_approval"])
        self.assertIsNone(create["input_schema"])
        self.assertEqual(create["risk"], "unknown")

    def test_connector_schema_is_validated_before_execution(self):
        self.assertTrue(self.registry.validate_arguments("app.calendar.events.read", {"limit": 10}))
        with self.assertRaises(ValueError):
            self.registry.validate_arguments("app.calendar.events.read", {"limit": "many"})
        with self.assertRaises(ValueError):
            self.registry.validate_arguments("app.calendar.events.create", {})

    def test_connector_ids_are_namespaced_and_resolvable(self):
        item = self.registry.get("app.calendar.events.create")
        self.assertEqual(item["app_id"], "calendar")
        self.assertEqual(item["capability_id"], "app.calendar.events.create")
        with self.assertRaises(KeyError):
            self.registry.get("events.create")

    def test_builtin_argument_validation_delegates_to_existing_schema(self):
        self.assertTrue(self.registry.validate_builtin_arguments("device.battery", {}))
        with self.assertRaises(ValueError):
            self.registry.validate_builtin_arguments("app.calendar.events.read", {})

    def test_catalogue_does_not_expose_handlers_or_mutate_source_schema(self):
        items = self.registry.list_capabilities()
        self.assertTrue(all("handler" not in item for item in items))
        battery = next(item for item in items if item["capability_id"] == "device.battery")
        battery["input_schema"]["properties"]["injected"] = {"type": "string"}
        self.assertNotIn(
            "injected",
            self.registry.get("device.battery")["input_schema"]["properties"],
        )

    def test_catalogue_is_live_when_trusted_connector_is_registered_later(self):
        class ExtraConnector(Connector):
            app_id = "notes"
            display_name = "Notes"

            def capabilities(self):
                return [AppCapability("notes.read", "Read notes")]

        self.connectors.register(ExtraConnector())
        self.assertIsNotNone(self.registry.get("app.notes.notes.read"))

    def test_empty_injected_registry_is_not_replaced_by_global_defaults(self):
        empty = UnifiedCapabilityRegistry(
            builtin_registry=CapabilityRegistry(capabilities=()),
            connector_registry=None,
        )
        self.assertEqual(empty.list_capabilities(), [])

    def test_connection_probe_failure_does_not_hide_registered_capabilities(self):
        class BrokenConnectionConnector(Connector):
            app_id = "broken"

            def is_connected(self):
                raise RuntimeError("connection state unavailable")

        registry = AppConnectorRegistry()
        registry.register(BrokenConnectionConnector())
        catalogue = UnifiedCapabilityRegistry(
            builtin_registry=CapabilityRegistry(capabilities=()),
            connector_registry=registry,
        )
        self.assertEqual(
            catalogue.get("app.broken.events.read")["source"],
            "app_connector",
        )


if __name__ == "__main__":
    unittest.main()
