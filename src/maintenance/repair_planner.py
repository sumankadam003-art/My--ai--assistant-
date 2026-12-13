"""Deterministic maintenance planner.

This planner translates sanitized diagnostic findings into bounded next steps.
It never generates patches, executes commands, installs packages, or modifies files.
Only explicitly registered repair strategies may eventually produce proposals.
"""
from __future__ import annotations

from typing import Mapping


_STATUS_ACTIONS = {
    "MISSING": (
        "MANUAL_INTERVENTION_REQUIRED",
        "Compare the expected component path with the repository tree. Do not recreate or overwrite files automatically.",
    ),
    "AUTH_ERROR": (
        "MANUAL_INTERVENTION_REQUIRED",
        "Review the provider credential privately in the local environment. Never send credentials in a repair request.",
    ),
    "RATE_LIMITED": (
        "RETRY_LATER",
        "Check provider quota and retry policy. Do not rotate credentials or change provider settings automatically.",
    ),
    "TIMEOUT": (
        "CHECK_CONNECTIVITY",
        "Check local connectivity, endpoint availability and service load before changing configuration.",
    ),
    "OFFLINE": (
        "CHECK_SERVICE",
        "Check whether the configured local service is running and whether its endpoint is correct. Do not start or reconfigure it automatically.",
    ),
    "UNAVAILABLE": (
        "MANUAL_INTERVENTION_REQUIRED",
        "Inspect the provider response and adapter logs locally before proposing a code change.",
    ),
    "CHECK_ERROR": (
        "MANUAL_INTERVENTION_REQUIRED",
        "Inspect the diagnostic adapter and reproduce the check failure before changing source code.",
    ),
    "UNVERIFIED": (
        "VERIFICATION_REQUIRED",
        "This component was not independently checked. Run a supported device-side diagnostic before treating it as faulty.",
    ),
    "NOT_CONFIGURED": (
        "CONFIGURATION_REVIEW",
        "Confirm whether this capability is intended to be enabled. If so, configure it locally and keep secrets out of diagnostic output.",
    ),
}


class RepairPlanningError(ValueError):
    """Raised when a diagnostic report cannot be safely planned."""


class RepairPlanner:
    """Create reviewable next-step plans from sanitized diagnostic findings."""

    def plan(self, report: Mapping) -> dict:
        if not isinstance(report, Mapping) or report.get("success") is not True:
            raise RepairPlanningError("A successful diagnostic report is required.")
        if report.get("read_only") is not True or report.get("personal_data_accessed") is not False:
            raise RepairPlanningError("Diagnostic report does not satisfy the read-only privacy contract.")
        findings = report.get("findings")
        if not isinstance(findings, list) or len(findings) > 100:
            raise RepairPlanningError("Diagnostic findings are missing or exceed the planning limit.")

        items = []
        for finding in findings:
            if not isinstance(finding, Mapping):
                raise RepairPlanningError("Diagnostic finding has an invalid structure.")
            finding_id = finding.get("id")
            status = finding.get("status")
            category = finding.get("category")
            if not all(isinstance(value, str) and value.strip() for value in (finding_id, status, category)):
                raise RepairPlanningError("Diagnostic finding is missing its identity or status.")
            if status in {"AVAILABLE", "ONLINE", "TESTS_PASSED"}:
                continue
            action, instruction = _STATUS_ACTIONS.get(
                status,
                ("MANUAL_INTERVENTION_REQUIRED", "Review this unrecognized finding manually; no automated repair rule exists."),
            )
            items.append({
                "finding_id": finding_id,
                "category": category,
                "status": status,
                "action": action,
                "instruction": instruction,
                "repair_proposal_created": False,
                "reason": "No trusted, tested patch strategy is registered for this finding.",
            })

        return {
            "success": True,
            "planner": "deterministic",
            "read_only": True,
            "patches_generated": False,
            "automatic_execution": False,
            "items": items,
            "summary": {
                "findings_reviewed": len(findings),
                "action_items": len(items),
                "repairable": 0,
                "manual_intervention": sum(
                    item["action"] == "MANUAL_INTERVENTION_REQUIRED" for item in items
                ),
            },
        }
