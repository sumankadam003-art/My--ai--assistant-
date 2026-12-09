import unittest

from src.control_plane.execution import CentralExecutionEngine, ExecutionOutcome


class FakeCapabilityRegistry:
    def __init__(self):
        self.validated = []

    def validate_builtin_arguments(self, capability_id, arguments):
        self.validated.append((capability_id, dict(arguments)))
        if set(arguments) - {"mode"}:
            raise ValueError("Unexpected argument.")
        return True


class FakeAuthorization:
    def __init__(self, descriptor=None, owner_id="owner"):
        self.descriptor = descriptor or {
            "capability_id": "device.camera.open",
            "source": "builtin",
            "platforms": ["android", "termux"],
        }
        self.owner_id = owner_id
        self.calls = []
        self.capability_registry = FakeCapabilityRegistry()

    def authorize_execution(self, token, capability_id, arguments, approval_token):
        self.calls.append((token, capability_id, dict(arguments), approval_token))
        return {"owner_id": self.owner_id, "descriptor": dict(self.descriptor)}


class CentralExecutionEngineTests(unittest.TestCase):
    def setUp(self):
        self.auth = FakeAuthorization()
        self.calls = []
        self.engine = CentralExecutionEngine(
            authorization_service=self.auth,
            adapters={
                "android": lambda **kwargs: (
                    self.calls.append(kwargs) or {
                        "status": "handoff_required",
                        "message": "Review and complete this action on Android.",
                        "data": {"operation": "launch_app"},
                    }
                ),
                "python": lambda **kwargs: {
                    "status": "unverified",
                    "message": "Python handler returned; outcome not independently verified.",
                },
                "app_connector": lambda **kwargs: {
                    "status": "completed",
                    "message": "Connector operation verified.",
                    "data": {"verification": "verified"},
                },
            },
        )

    def test_authorizes_and_validates_before_android_handoff(self):
        result = self.engine.execute(
            "session", "device.camera.open", {"mode": "photo"},
            target="android", approval_token="receipt",
        )
        self.assertEqual(result.status, "handoff_required")
        self.assertEqual(len(self.auth.calls), 1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.auth.calls[0][3], "receipt")
        self.assertEqual(
            self.auth.capability_registry.validated,
            [("device.camera.open", {"mode": "photo"})],
        )

    def test_android_handoff_cannot_be_reported_as_completed(self):
        with self.assertRaises(ValueError):
            ExecutionOutcome(
                "completed", "done", "android", "device.camera.open", "owner",
            )

    def test_connector_capability_cannot_use_python_or_android(self):
        self.auth.descriptor = {
            "capability_id": "app.calendar.create",
            "source": "app_connector",
        }
        result = self.engine.execute(
            "session", "app.calendar.create", {}, target="python",
        )
        self.assertEqual(result.status, "unsupported")
        self.assertEqual(self.calls, [])

    def test_connector_schema_validates_arguments_before_adapter(self):
        self.auth.descriptor = {
            "capability_id": "app.demo.change",
            "source": "app_connector",
            "input_schema": {
                "type": "object",
                "properties": {"item_id": {"type": "string", "minLength": 1}},
                "required": ["item_id"],
                "additionalProperties": False,
            },
        }
        result = self.engine.execute(
            "session", "app.demo.change", {"item_id": "shield_8h"},
            target="app_connector", approval_token="receipt",
        )
        self.assertEqual(result.status, "completed")

    def test_connector_completion_without_verification_is_unverified(self):
        self.auth.descriptor = {
            "capability_id": "app.demo.change",
            "source": "app_connector",
            "input_schema": {"type": "object", "properties": {}},
        }
        engine = CentralExecutionEngine(
            authorization_service=self.auth,
            adapters={"app_connector": lambda **kwargs: {
                "status": "completed",
                "message": "Connector adapter returned without verification.",
            }},
        )
        result = engine.execute(
            "session", "app.demo.change", {},
            target="app_connector", approval_token="receipt",
        )
        self.assertEqual(result.status, "unverified")
        self.assertEqual(result.data["verification"], "unverified")

    def test_connector_schema_rejects_missing_and_extra_arguments(self):
        self.auth.descriptor = {
            "capability_id": "app.demo.change",
            "source": "app_connector",
            "input_schema": {
                "type": "object",
                "properties": {"item_id": {"type": "string", "minLength": 1}},
                "required": ["item_id"],
                "additionalProperties": False,
            },
        }
        for arguments in ({}, {"item_id": "shield", "unexpected": True}, {"item_id": ""}):
            result = self.engine.execute(
                "session", "app.demo.change", arguments,
                target="app_connector", approval_token="receipt",
            )
            self.assertEqual(result.status, "failed")
        self.assertEqual(self.calls, [])

    def test_connector_without_schema_fails_closed(self):
        self.auth.descriptor = {
            "capability_id": "app.demo.change",
            "source": "app_connector",
        }
        result = self.engine.execute(
            "session", "app.demo.change", {},
            target="app_connector", approval_token="receipt",
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(self.calls, [])

    def test_schema_validation_failure_is_not_reported_as_auth_denial(self):
        class InvalidArguments:
            def authorize_execution(self, *args, **kwargs):
                raise ValueError("schema mismatch")
        engine = CentralExecutionEngine(
            authorization_service=InvalidArguments(),
            adapters={"app_connector": lambda **kwargs: self.calls.append(kwargs)},
        )
        result = engine.execute(
            "session", "app.demo.write", {"bad": True},
            target="app_connector", approval_token="receipt",
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(self.calls, [])

    def test_builtin_capability_cannot_use_connector_adapter(self):
        result = self.engine.execute(
            "session", "device.camera.open", {}, target="app_connector",
        )
        self.assertEqual(result.status, "unsupported")

    def test_platform_mismatch_is_rejected(self):
        self.auth.descriptor["platforms"] = ["android"]
        result = self.engine.execute(
            "session", "device.camera.open", {}, target="python",
        )
        self.assertEqual(result.status, "unsupported")

    def test_invalid_arguments_do_not_reach_adapter(self):
        result = self.engine.execute(
            "session", "device.camera.open", {"unexpected": "value"},
            target="android",
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(self.calls, [])

    def test_missing_adapter_fails_closed(self):
        engine = CentralExecutionEngine(
            authorization_service=self.auth, adapters={},
        )
        result = engine.execute(
            "session", "device.camera.open", {}, target="android",
        )
        self.assertEqual(result.status, "unsupported")

    def test_authorization_failure_never_calls_adapter(self):
        class Denied:
            def authorize_execution(self, *args, **kwargs):
                raise PermissionError("no")
        engine = CentralExecutionEngine(
            authorization_service=Denied(),
            adapters={"android": lambda **kwargs: self.calls.append(kwargs)},
        )
        result = engine.execute(
            "session", "device.camera.open", {}, target="android",
        )
        self.assertEqual(result.status, "authorization_denied")
        self.assertEqual(self.calls, [])

    def test_adapter_exception_is_reported_as_failure(self):
        engine = CentralExecutionEngine(
            authorization_service=self.auth,
            adapters={"android": lambda **kwargs: 1 / 0},
        )
        result = engine.execute(
            "session", "device.camera.open", {}, target="android",
        )
        self.assertEqual(result.status, "failed")

    def test_malformed_adapter_result_fails_closed(self):
        engine = CentralExecutionEngine(
            authorization_service=self.auth,
            adapters={"android": lambda **kwargs: {"status": "completed", "message": ""}},
        )
        result = engine.execute(
            "session", "device.camera.open", {}, target="android",
        )
        self.assertEqual(result.status, "failed")

    def test_invalid_target_and_capability_are_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.execute("session", "device.camera.open", {}, target="cloud")
        with self.assertRaises(ValueError):
            self.engine.execute("session", "", {}, target="android")


if __name__ == "__main__":
    unittest.main()
