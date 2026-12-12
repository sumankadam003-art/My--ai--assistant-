"""Read-only diagnostic report engine for Neha's maintenance workshop.

This module inspects existing component readiness. It never repairs, restarts,
writes files, changes configuration, invokes chat history, or runs model inference.
"""
import importlib.util
import platform
import time
from pathlib import Path

try:
    from . import maintenance_health
except ImportError:
    import maintenance_health


PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Presence checks are deliberately limited to known, non-secret source files.
CORE_COMPONENTS = {
    "chat_gateway": "src/neha_gateway.py",
    "request_orchestrator": "src/request_orchestrator.py",
    "action_engine": "src/action_engine.py",
    "cloud_memory": "src/cloud_memory.py",
    "research_controller": "src/research_controller.py",
    "voice": "src/voice.py",
    "screen_vision": "src/app_connectors/vision.py",
    "maintenance_auth": "src/maintenance_session.py",
}


def _finding(check_id, category, status, evidence, probable_cause, next_step):
    return {
        "id": check_id,
        "category": category,
        "status": status,
        "evidence": evidence,
        "probable_cause": probable_cause,
        "next_step": next_step,
    }


def _component_findings():
    findings = []
    for component, relative_path in CORE_COMPONENTS.items():
        exists = (PROJECT_ROOT / relative_path).is_file()
        findings.append(_finding(
            "component." + component,
            "Neha Components",
            "AVAILABLE" if exists else "MISSING",
            "Expected source file is present." if exists else "Expected source file was not found.",
            "No issue indicated." if exists else "The component file may have been moved, renamed, or omitted.",
            "No action required." if exists else "Review the repository structure before considering any repair.",
        ))
    return findings


def _runtime_findings():
    findings = [
        _finding(
            "runtime.python",
            "Backend Runtime",
            "AVAILABLE",
            "Python " + platform.python_version() + " is executing the diagnostic request.",
            "No issue indicated.",
            "No action required.",
        )
    ]
    for module in ("httpx",):
        try:
            present = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            present = False
        findings.append(_finding(
            "dependency." + module,
            "Backend Dependencies",
            "AVAILABLE" if present else "MISSING",
            module + (" is import-discoverable." if present else " is not import-discoverable."),
            "No issue indicated." if present else "A required Python dependency may be absent.",
            "No action required." if present else "Review the project's dependency manifest; no installation was attempted.",
        ))
    return findings


def _service_finding(check_id, category, result):
    status = result.get("status", "UNKNOWN")
    detail = result.get("detail", "No diagnostic evidence was returned.")
    evidence = detail if isinstance(detail, str) else "A structured status response was returned."
    causes = {
        "ONLINE": ("No issue indicated.", "No action required."),
        "AVAILABLE": ("No issue indicated.", "No action required."),
        "NOT_CONFIGURED": ("This capability is not configured in the current environment.", "Confirm whether this capability is intended to be enabled."),
        "AUTH_ERROR": ("The configured credential was rejected.", "Review credential configuration privately; never paste credentials into diagnostics."),
        "RATE_LIMITED": ("The service is reachable but currently rate-limited.", "Check provider quota and retry policy later."),
        "TIMEOUT": ("The service did not respond within the diagnostic timeout.", "Check connectivity and service load before changing configuration."),
        "OFFLINE": ("The configured endpoint could not be reached.", "Check whether the service is running and the endpoint is correct."),
        "UNAVAILABLE": ("The service returned an unsuccessful or uninterpretable response.", "Review the provider status and configuration before proposing a repair."),
    }
    cause, step = causes.get(status, ("The check did not produce a recognized status.", "Review this finding before taking action."))
    return _finding(check_id, category, status, evidence, cause, step)


def run_diagnostics():
    """Run bounded, read-only checks and return a sanitized report."""
    started = time.time()
    findings = _runtime_findings() + _component_findings()

    # Reuse the existing bounded GET-only checks. No chat history or memories
    # are passed to any provider; no inference is run by this report.
    for check_id, category, check in (
        ("service.local_ai", "Local AI", maintenance_health.check_local_ai),
        ("service.gemini", "AI Providers", maintenance_health.check_gemini),
        ("service.groq", "AI Providers", maintenance_health.check_groq),
        ("service.cloud_memory", "Cloud Memory", maintenance_health.check_cloud_memory),
    ):
        try:
            findings.append(_service_finding(check_id, category, check()))
        except Exception:
            findings.append(_finding(
                check_id, category, "CHECK_ERROR",
                "The check failed safely; internal exception details were withheld.",
                "The diagnostic adapter could not complete its check.",
                "Review the adapter implementation and test it before proposing a change.",
            ))

    # The server cannot independently inspect the Expo screen or Android
    # accessibility service. Do not infer mobile health from this API call.
    findings.append(_finding(
        "mobile.app",
        "Mobile App",
        "UNVERIFIED",
        "The backend cannot independently inspect the current Expo UI or Android device services.",
        "No mobile-side diagnostic handshake is implemented yet.",
        "A later mobile diagnostic adapter can report app and accessibility status with explicit user permission.",
    ))

    counts = {}
    for item in findings:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    failed = sum(counts.get(status, 0) for status in ("MISSING", "AUTH_ERROR", "OFFLINE", "TIMEOUT", "UNAVAILABLE", "CHECK_ERROR"))
    overall = "ISSUES_FOUND" if failed else ("REVIEW_REQUIRED" if counts.get("UNVERIFIED", 0) or counts.get("NOT_CONFIGURED", 0) else "NO_ISSUES_DETECTED")
    return {
        "success": True,
        "read_only": True,
        "inference_performed": False,
        "personal_data_accessed": False,
        "started_at": started,
        "completed_at": time.time(),
        "duration_ms": round((time.time() - started) * 1000),
        "overall_status": overall,
        "summary": counts,
        "findings": findings,
    }
