import unittest

from src.app_connectors.framework import AppCapability, AppConnectorRegistry
from src.control_plane.capabilities import PlannerCapabilityRegistry, UnifiedCapabilityRegistry


class ReadyConnector:
    app_id = 'calendar'
    display_name = 'Calendar'
    def capabilities(self):
        return [AppCapability(
            'events.create', 'Create a calendar event',
            required_permissions=('calendar.write',),
            requires_approval=True,
            input_schema={
                'type': 'object',
                'properties': {'title': {'type': 'string', 'minLength': 1}},
                'required': ['title'],
                'additionalProperties': False,
            },
        )]
    def connect(self): return True
    def disconnect(self): return None
    def is_connected(self): return True
    def execute(self, capability_id, arguments):
        raise AssertionError('Planning must never execute a connector.')


class PlannerCapabilityRegistryTests(unittest.TestCase):
    def test_unified_builtin_catalogue_is_available_to_planner(self):
        unified = UnifiedCapabilityRegistry()
        planner = PlannerCapabilityRegistry(unified)
        self.assertEqual(planner.get('app.youtube.open').source, 'builtin')
        self.assertTrue(planner.validate_arguments('device.battery', {}))

    def test_connected_schema_backed_connector_is_discoverable(self):
        connectors = AppConnectorRegistry(permission_checker=lambda actor, permission: True)
        connectors.register(ReadyConnector())
        unified = UnifiedCapabilityRegistry(connector_registry=connectors)
        planner = PlannerCapabilityRegistry(unified)
        capability = planner.get('app.calendar.events.create')
        self.assertEqual(capability.source, 'app_connector')
        self.assertEqual(capability.app_id, 'calendar')
        self.assertTrue(planner.validate_arguments(
            'app.calendar.events.create', {'title': 'Doctor appointment'}
        ))

    def test_connector_arguments_are_validated_against_trusted_schema(self):
        connectors = AppConnectorRegistry(permission_checker=lambda actor, permission: True)
        connectors.register(ReadyConnector())
        planner = PlannerCapabilityRegistry(UnifiedCapabilityRegistry(connector_registry=connectors))
        with self.assertRaises(ValueError):
            planner.validate_arguments('app.calendar.events.create', {})

    def test_disconnected_connector_is_not_offered_to_planner(self):
        class Disconnected(ReadyConnector):
            def is_connected(self): return False
        connectors = AppConnectorRegistry()
        connectors.register(Disconnected())
        planner = PlannerCapabilityRegistry(UnifiedCapabilityRegistry(connector_registry=connectors))
        with self.assertRaises(KeyError):
            planner.get('app.calendar.events.create')


if __name__ == '__main__':
    unittest.main()
