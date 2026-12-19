"""Conservative automatic maintenance planning.

Only trusted diagnostic IDs and scanner-produced project-relative paths can
select bounded repair candidates. Planning is read-only and never contacts a
model or changes project files.
"""
from __future__ import annotations

from typing import Mapping


# The fixed mappings and discovered-source validation deliberately exclude
# authentication, permissions, secrets, cloud memory, API routing, execution,
# approval, database, deployment and other protected subsystems.
_SAFE_SOURCE_PATHS = {
    "source.chat_gateway": "src/neha_gateway.py",
    "source.request_orchestrator": "src/request_orchestrator.py",
    "source.action_engine": "src/action_engine.py",
    "source.research_controller": "src/research_controller.py",
    "source.voice": "src/voice.py",
    "source.screen_vision": "src/app_connectors/vision.py",
    "source.maintenance_health": "src/maintenance_health.py",
    "source.maintenance_diagnostics": "src/maintenance_diagnostics.py",
}
_REPAIRABLE_STATUSES = frozenset({"SOURCE_SYNTAX_ERROR", "SOURCE_UNREADABLE"})
_PROTECTED_PATH_PARTS = frozenset({
    "auth", "authorization", "security", "permission", "credential",
    "credentials", "secret", "secrets", "token", "approval",
})


def _validated_source_path(path):
    """Accept only project-relative Python source paths outside protected areas."""
    if not isinstance(path, str) or len(path) > 240 or "\\" in path:
        return None
    parts = path.split("/")
    if (
        len(parts) < 2 or parts[0] not in {"src", "tests"}
        or any(part in {"", ".", ".."} or part.startswith(".") for part in parts)
        or any(any(token in part.lower() for token in _PROTECTED_PATH_PARTS) for part in parts)
        or not path.endswith((".py", ".pyi"))
    ):
        return None
    return path


def _discovered_source_path(finding):
    """Accept only scanner-tagged, project-relative Python source paths."""
    if not str(finding.get("id", "")).startswith("source.discovered."):
        return None
    return _validated_source_path(finding.get("source_path"))


class AutomaticRepairPlanningError(ValueError):
    """Raised when an automatic maintenance input is unsafe."""


class AutomaticRepairPlanner:
    """Map trusted syntax and failed-test diagnostics to bounded repair candidates."""

    def plan(self, report: Mapping) -> dict:
        if not isinstance(report, Mapping) or report.get("success") is not True:
            raise AutomaticRepairPlanningError("A successful diagnostic report is required.")
        if report.get("read_only") is not True or report.get("personal_data_accessed") is not False:
            raise AutomaticRepairPlanningError("Only privacy-safe, read-only diagnostics can be planned.")
        findings = report.get("findings")
        if not isinstance(findings, list) or len(findings) > 100:
            raise AutomaticRepairPlanningError("Diagnostic findings are missing or exceed the planning limit.")

        items = []
        candidates = []
        seen = set()
        for finding in findings:
            if not isinstance(finding, Mapping):
                raise AutomaticRepairPlanningError("A diagnostic finding has an invalid structure.")
            finding_id, status = finding.get("id"), finding.get("status")
            if not isinstance(finding_id, str) or not isinstance(status, str):
                raise AutomaticRepairPlanningError("A finding is missing its identity or status.")
            if status in {"AVAILABLE", "ONLINE", "TESTS_PASSED", "SOURCE_VALID", "CLIENT_CONNECTED"}:
                continue
            # Failed curated tests may identify production source frames.
            # Only paths under src/ are eligible; test files themselves are never
            # rewritten merely because an assertion failed.
            if finding_id == "tests.repair_planner" and status == "TESTS_FAILED":
                for candidate_path in finding.get("source_paths", []):
                    path = _validated_source_path(candidate_path)
                    if path and path not in seen and len(candidates) < 5:
                        seen.add(path)
                        candidates.append(path)
                        items.append({
                            "finding_id": finding_id,
                            "status": status,
                            "state": "AI_REPAIR_CANDIDATE",
                            "source_path": path,
                            "next_step": "A failed curated test referenced this production source file. Review the exact patch and risk; no source is sent until explicit consent.",
                            "automatic_execution": False,
                        })
                if any(item["finding_id"] == finding_id and item["state"] == "AI_REPAIR_CANDIDATE" for item in items):
                    continue

            path = _SAFE_SOURCE_PATHS.get(finding_id)
            if path is None:
                path = _discovered_source_path(finding)
            if path and status in _REPAIRABLE_STATUSES and path not in seen and len(candidates) < 5:
                seen.add(path)
                candidates.append(path)
                items.append({
                    "finding_id": finding_id,
                    "status": status,
                    "state": "AI_REPAIR_CANDIDATE",
                    "source_path": path,
                    "next_step": "Prepare a local preview. No source is sent to OpenRouter until the owner explicitly confirms the exact preview.",
                    "automatic_execution": False,
                })
            else:
                items.append({
                    "finding_id": finding_id,
                    "status": status,
                    "state": "MANUAL_REVIEW_REQUIRED",
                    "source_path": None,
                    "next_step": "No registered low-risk repair mapping exists. Review this finding manually.",
                    "automatic_execution": False,
                })

        return {
            "success": True,
            "planner": "automatic_conservative",
            "read_only": True,
            "provider_contacted": False,
            "source_shared": False,
            "files_modified": False,
            "automatic_execution": False,
            "items": items,
            "candidate_files": candidates,
            "summary": {
                "findings_reviewed": len(findings),
                "repair_candidates": len(candidates),
                "manual_review": sum(item["state"] == "MANUAL_REVIEW_REQUIRED" for item in items),
            },
        }
