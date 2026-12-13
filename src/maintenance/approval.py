"""Explicit, short-lived owner approvals for immutable maintenance proposals.

This module issues authorization receipts only. It never applies patches or writes files.
The caller must authenticate the maintenance session before calling this service.
"""
from typing import Mapping

try:
    from ..action_authorization import ApprovalStore
except ImportError:
    from action_authorization import ApprovalStore

from .risk_assessment import risk_rank

_ACTION = "maintenance.apply_repair"
_CONFIRMATIONS = {
    "high": "APPROVE HIGH RISK",
    "critical": "APPROVE CRITICAL RISK",
}


class MaintenanceApprovalError(ValueError):
    """Raised when a maintenance proposal cannot be approved."""


class MaintenanceApprovalService:
    def __init__(self, approval_store):
        if not isinstance(approval_store, ApprovalStore):
            raise TypeError("A valid ApprovalStore is required.")
        self._store = approval_store

    @staticmethod
    def review_payload(proposal: Mapping):
        """Return the complete information the UI must show before consent."""
        if not isinstance(proposal, Mapping):
            serializer = getattr(proposal, "to_dict", None)
            if not callable(serializer):
                raise MaintenanceApprovalError("A maintenance proposal is required.")
            try:
                proposal = serializer()
            except Exception as exc:
                raise MaintenanceApprovalError("The maintenance proposal could not be serialized safely.") from exc
            if not isinstance(proposal, Mapping):
                raise MaintenanceApprovalError("The serialized maintenance proposal is invalid.")
        required = ("proposal_id", "proposal_digest", "title", "why", "how",
                    "affected_files", "risk_level", "critical_outcomes",
                    "verification_steps", "recovery_plan")
        if any(key not in proposal for key in required):
            raise MaintenanceApprovalError("The proposal is missing review information.")
        if not isinstance(proposal["proposal_digest"], str) or len(proposal["proposal_digest"]) != 64:
            raise MaintenanceApprovalError("The proposal digest is invalid.")
        level = proposal["risk_level"]
        risk_rank(level)
        return {
            "proposal_id": proposal["proposal_id"],
            "proposal_digest": proposal["proposal_digest"],
            "title": proposal["title"],
            "why": proposal["why"],
            "how": proposal["how"],
            "affected_files": list(proposal["affected_files"]),
            "patch": proposal.get("patch", ""),
            "risk_level": level,
            "risk_label": level.upper(),
            "critical_outcomes": list(proposal["critical_outcomes"]),
            "verification_steps": list(proposal["verification_steps"]),
            "recovery_plan": proposal["recovery_plan"],
            "risk_reasons": list(proposal.get("risk_reasons", [])),
            "approval_required": True,
            "backup_required": True,
            "backup_policy": "A verified copy of every affected file is created before the first write.",
            "extra_confirmation": _CONFIRMATIONS.get(level),
            "execution_enabled": True,
        }

    def request_approval(self, proposal: Mapping, owner_id: str, confirmation=None):
        review = self.review_payload(proposal)
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise MaintenanceApprovalError("An authenticated owner is required.")
        required = _CONFIRMATIONS.get(review["risk_level"])
        if required and confirmation != required:
            raise MaintenanceApprovalError("The required risk confirmation was not provided.")
        arguments = {
            "proposal_id": review["proposal_id"],
            "proposal_digest": review["proposal_digest"],
            "risk_level": review["risk_level"],
        }
        token = self._store.issue(_ACTION, arguments, owner_id)
        return {
            "success": True,
            "approval_token": token,
            "expires_in_seconds": self._store.ttl_seconds,
            "proposal_digest": review["proposal_digest"],
            "risk_level": review["risk_level"],
            "execution_enabled": True,
        }

    def consume_approval(self, token: str, proposal: Mapping, owner_id: str):
        review = self.review_payload(proposal)
        arguments = {
            "proposal_id": review["proposal_id"],
            "proposal_digest": review["proposal_digest"],
            "risk_level": review["risk_level"],
        }
        return self._store.consume(token, _ACTION, arguments, owner_id)
