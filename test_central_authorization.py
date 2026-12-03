import unittest

from src.action_authorization import ApprovalStore, AuthorizationError
from src.control_plane.authorization import (
    CapabilityAuthorizationError, CentralAuthorizationService,
)


class Registry:
    def __init__(self):
        self.items = {
            "device.read": {
                "capability_id": "device.read",
                "source": "builtin",
                "required_permissions": ["device.read"],
                "requires_approval": False,
                "risk": "low",
            },
            "app.unknown.write": {
                "capability_id": "app.unknown.write",
                "source": "app_connector",
                "required_permissions": [],
                "requires_approval": False,
                "risk": "unknown",
                "input_schema": None,
            },
            "files.delete": {
                "capability_id": "files.delete",
                "source": "builtin",
                "required_permissions": ["files.delete"],
                "requires_approval": True,
                "risk": "high",
            },
            "app.demo.write": {
                "capability_id": "app.demo.write",
                "source": "app_connector",
                "required_permissions": [],
                "requires_approval": True,
                "risk": "high",
                "input_schema": {
                    "type": "object",
                    "properties": {"name": {"type": "string", "minLength": 1}},
                    "required": ["name"],
                    "additionalProperties": False,
                },
            },
        }

    def validate_builtin_arguments(self, capability_id, arguments):
        return True

    def get(self, capability_id):
        if capability_id not in self.items:
            raise KeyError(capability_id)
        return dict(self.items[capability_id])


class CentralAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.allowed = {"device.read", "files.delete"}
        self.store = ApprovalStore(ttl_seconds=30)
        self.service = CentralAuthorizationService(
            owner_id="owner-1",
            session_verifier=lambda token: (
                {"id": "owner-1"} if token == "valid" else
                ({"id": "other"} if token == "other" else None)
            ),
            capability_registry=Registry(),
            permission_checker=lambda actor, permission: (
                actor == "owner-1" and permission in self.allowed
            ),
            approval_store=self.store,
        )

    def test_read_capability_requires_owner_and_permission_but_no_receipt(self):
        result = self.service.authorize_execution("valid", "device.read", {})
        self.assertEqual(result["owner_id"], "owner-1")

    def test_sensitive_capability_requires_explicit_owner_confirmation(self):
        with self.assertRaises(CapabilityAuthorizationError):
            self.service.request_approval(
                "valid", "files.delete", {"path": "notes.txt"},
                owner_confirmed=False,
            )

    def test_approval_is_bound_to_capability_arguments_and_owner(self):
        approval = self.service.request_approval(
            "valid", "files.delete", {"path": "notes.txt"},
            owner_confirmed=True,
        )
        with self.assertRaises(CapabilityAuthorizationError):
            self.service.authorize_execution(
                "valid", "files.delete", {"path": "other.txt"},
                approval["approval_token"],
            )
        with self.assertRaises(CapabilityAuthorizationError):
            self.service.authorize_execution(
                "valid", "files.delete", {"path": "notes.txt"},
                approval["approval_token"],
            )

    def test_receipt_is_single_use(self):
        approval = self.service.request_approval(
            "valid", "files.delete", {"path": "notes.txt"},
            owner_confirmed=True,
        )
        self.service.authorize_execution(
            "valid", "files.delete", {"path": "notes.txt"},
            approval["approval_token"],
        )
        with self.assertRaises(CapabilityAuthorizationError):
            self.service.authorize_execution(
                "valid", "files.delete", {"path": "notes.txt"},
                approval["approval_token"],
            )

    def test_denies_unknown_owner_or_missing_permission(self):
        with self.assertRaises(AuthorizationError):
            self.service.authorize_execution("other", "device.read", {})
        self.allowed.remove("device.read")
        with self.assertRaises(CapabilityAuthorizationError):
            self.service.authorize_execution("valid", "device.read", {})

    def test_connector_without_trusted_schema_is_not_approvable_or_executable(self):
        with self.assertRaisesRegex(
            CapabilityAuthorizationError, "no trusted input schema"
        ):
            self.service.request_approval(
                "valid", "app.unknown.write", {}, owner_confirmed=True,
            )
        with self.assertRaisesRegex(
            CapabilityAuthorizationError, "no trusted input schema"
        ):
            self.service.authorize_execution("valid", "app.unknown.write", {})

    def test_invalid_connector_arguments_do_not_consume_receipt(self):
        approval = self.service.request_approval(
            "valid", "app.demo.write", {"name": "Neha"},
            owner_confirmed=True,
        )
        with self.assertRaises(ValueError):
            self.service.authorize_execution(
                "valid", "app.demo.write", {"name": 42},
                approval["approval_token"],
            )
        result = self.service.authorize_execution(
            "valid", "app.demo.write", {"name": "Neha"},
            approval["approval_token"],
        )
        self.assertEqual(result["owner_id"], "owner-1")

    def test_unknown_capability_and_non_json_arguments_fail_closed(self):
        with self.assertRaises(CapabilityAuthorizationError):
            self.service.authorize_execution("valid", "unknown", {})
        with self.assertRaises(ValueError):
            self.service.request_approval(
                "valid", "files.delete", {"bad": object()},
                owner_confirmed=True,
            )


if __name__ == "__main__":
    unittest.main()
