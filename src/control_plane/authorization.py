"""Central owner authorization, permission policy, and one-time approvals.

The service is fail-closed. It consumes trusted capability metadata, never
trusts model output as consent, and binds receipts to owner, capability and
exact JSON arguments. Existing action and connector execution services remain
responsible for their domain-specific input validation and execution.
"""
from typing import Mapping

try:
    from ..action_authorization import ApprovalStore, AuthorizationError, OwnerAuthorizer
except ImportError:
    from action_authorization import ApprovalStore, AuthorizationError, OwnerAuthorizer


class CapabilityAuthorizationError(PermissionError):
    """Raised when a capability is not authorized by owner policy."""


class CentralAuthorizationService:
    def __init__(
        self, *, owner_id, session_verifier, capability_registry,
        permission_checker, approval_store=None,
    ):
        if capability_registry is None or not callable(getattr(capability_registry, "get", None)):
            raise TypeError("A trusted capability registry is required.")
        if not callable(permission_checker):
            raise TypeError("A permission checker is required.")
        self.owner_authorizer = OwnerAuthorizer(owner_id, session_verifier)
        self.capability_registry = capability_registry
        self.permission_checker = permission_checker
        self.approvals = approval_store or ApprovalStore(ttl_seconds=120)

    def _capability(self, capability_id):
        try:
            descriptor = self.capability_registry.get(capability_id)
        except (KeyError, ValueError, TypeError) as exc:
            raise CapabilityAuthorizationError("Capability is not registered.") from exc
        # Connector metadata without an application-owned input schema is
        # discoverable but not safe to approve or execute.
        if descriptor.get("source") == "app_connector" and not isinstance(
            descriptor.get("input_schema"), Mapping
        ):
            raise CapabilityAuthorizationError(
                "Connector capability has no trusted input schema and is not executable yet."
            )
        return descriptor

    def _validate_arguments(self, capability_id, descriptor, arguments):
        """Validate against trusted registry metadata before issuing or consuming approval."""
        if not isinstance(arguments, Mapping):
            raise ValueError("Capability arguments must be an object.")
        source = descriptor.get("source")
        if source == "builtin":
            validator = getattr(self.capability_registry, "validate_builtin_arguments", None)
            if not callable(validator):
                raise CapabilityAuthorizationError("Built-in argument validation is unavailable.")
            validator(capability_id, arguments)
            return
        if source == "app_connector":
            # The shared validator is independent of authorization and is also
            # called again by the execution engine immediately before dispatch.
            try:
                from .execution import _validate_json_schema
            except ImportError:
                from control_plane.execution import _validate_json_schema
            _validate_json_schema(descriptor.get("input_schema"), arguments)
            return
        if source == "toolbox":
            validator = getattr(self.capability_registry, "validate_toolbox_arguments", None)
            if not callable(validator):
                raise CapabilityAuthorizationError("Toolbox argument validation is unavailable.")
            validator(capability_id, arguments)
            return
        raise CapabilityAuthorizationError("Capability source is not trusted.")

    @staticmethod
    def _requires_approval(descriptor):
        # Unknown risk is treated conservatively; medium and above always
        # require a separate, single-use owner approval receipt.
        return (
            descriptor.get("requires_approval") is True
            or descriptor.get("risk", "unknown") in {"unknown", "medium", "high", "critical"}
        )

    def _owner_and_policy(self, access_token, descriptor):
        owner = self.owner_authorizer.authenticate_owner(access_token)
        permissions = descriptor.get("required_permissions", [])
        if not isinstance(permissions, (list, tuple)):
            raise CapabilityAuthorizationError("Capability permission metadata is invalid.")
        for permission in permissions:
            try:
                allowed = self.permission_checker(owner["id"], permission) is True
            except Exception:
                allowed = False
            if not allowed:
                raise CapabilityAuthorizationError("Required permission is not authorized.")
        return owner

    def authorize_request(self, access_token, capability_id):
        """Authenticate owner and enforce permissions before any action workflow."""
        descriptor = self._capability(capability_id)
        owner = self._owner_and_policy(access_token, descriptor)
        return {"owner_id": owner["id"], "descriptor": descriptor}

    def request_approval(self, access_token, capability_id, arguments, *, owner_confirmed):
        if owner_confirmed is not True:
            raise CapabilityAuthorizationError("Explicit owner confirmation is required.")
        if not isinstance(arguments, Mapping):
            raise ValueError("Capability arguments must be an object.")
        descriptor = self._capability(capability_id)
        owner = self._owner_and_policy(access_token, descriptor)
        self._validate_arguments(capability_id, descriptor, arguments)
        if not self._requires_approval(descriptor):
            raise CapabilityAuthorizationError("This capability does not require an approval receipt.")
        receipt = self.approvals.issue(capability_id, dict(arguments), owner["id"])
        return {
            "success": True,
            "approval_token": receipt,
            "expires_in_seconds": self.approvals.ttl_seconds,
            "capability_id": capability_id,
        }

    def authorize_execution(self, access_token, capability_id, arguments, approval_token=None):
        if not isinstance(arguments, Mapping):
            raise ValueError("Capability arguments must be an object.")
        descriptor = self._capability(capability_id)
        owner = self._owner_and_policy(access_token, descriptor)
        self._validate_arguments(capability_id, descriptor, arguments)
        if self._requires_approval(descriptor) and not self.approvals.consume(
            approval_token, capability_id, dict(arguments), owner["id"]
        ):
            raise CapabilityAuthorizationError("Approval is invalid, expired, or already used.")
        return {"owner_id": owner["id"], "descriptor": descriptor}
