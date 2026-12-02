import unittest

from src.request_orchestrator import RequestOrchestrator
from src.app_connectors.runtime import AppConnectorRuntime
from src.app_connectors.framework import AppCapability, ConnectorExecution


class DummyConnector:
    app_id = "sample"
    display_name = "Sample app"
    def capabilities(self):
        return (AppCapability("sample.read", "Read sample state", requires_approval=False),)
    def connect(self):
        return True
    def disconnect(self):
        pass
    def is_connected(self):
        return True
    def execute(self, capability_id, arguments):
        return ConnectorExecution(True, "completed", "read ok", "verified")


class NehaOrchestratorConnectorTests(unittest.TestCase):
    def test_orchestrator_owns_shared_connector_runtime(self):
        runtime = AppConnectorRuntime()
        runtime.register(DummyConnector())
        orchestrator = RequestOrchestrator(
            gateway=object(), action_brain=object(), connector_runtime=runtime,
        )
        self.assertEqual(orchestrator.list_connected_apps()[0]["app_id"], "sample")
        result = orchestrator.execute_app_capability(
            "sample", "sample.read", actor="owner",
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["verification"], "verified")

    def test_default_orchestrator_has_empty_connector_registry(self):
        orchestrator = RequestOrchestrator(gateway=object(), action_brain=object())
        self.assertEqual(orchestrator.list_connected_apps(), [])


if __name__ == "__main__":
    unittest.main()
