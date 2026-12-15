"""Read-only diagnostic report engine for Neha's maintenance workshop.

This module inspects existing component readiness. It never repairs, restarts,
writes files, changes configuration, invokes chat history, or runs model inference.
"""
import importlib.util
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

try:
    from . import maintenance_health
except ImportError:
    import maintenance_health


PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_TIMEOUT_SECONDS = 30
MAX_SOURCE_BYTES = 1_000_000
CURATED_TEST_MODULES = (
    "tests.test_maintenance_repair_planner",
    "tests.test_maintenance_automatic_repair",
    "tests.test_maintenance_automatic_repair_runner",
    "tests.test_openrouter_repair",
    "tests.test_maintenance_diagnostics",
    "tests.test_maintenance_approval",
    "tests.test_maintenance_repair_engine",
    "tests.test_maintenance_repair_executor",
    "tests.test_maintenance_history",
)
CURATED_TEST_COMMAND = (
    sys.executable, "-B", "-m", "unittest", *CURATED_TEST_MODULES,
)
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

SOURCE_VALIDATION_PATHS = {
    **CORE_COMPONENTS,
    "maintenance_api": "src/app_api.py",
    "maintenance_diagnostics": "src/maintenance_diagnostics.py",
    "maintenance_health": "src/maintenance_health.py",
}


def _finding(check_id, category, status, evidence, probable_cause, next_step, source_path=None, source_paths=None):
    severity = {
        "SOURCE_SYNTAX_ERROR": "high", "SOURCE_TOO_LARGE": "medium",
        "SOURCE_UNREADABLE": "medium", "SOURCE_PATH_REJECTED": "high",
        "TESTS_FAILED": "high", "TEST_ERROR": "high",
        "MISSING": "high", "AUTH_ERROR": "high", "CHECK_ERROR": "medium",
        "OFFLINE": "medium", "TIMEOUT": "medium", "TEST_TIMEOUT": "medium",
        "UNAVAILABLE": "medium", "RATE_LIMITED": "low",
        "UNVERIFIED": "info", "NOT_CONFIGURED": "info",
        "TEST_RUNNER_UNAVAILABLE": "medium", "SOURCE_VALID": "info",
        "TESTS_PASSED": "info", "AVAILABLE": "info", "ONLINE": "info",
        "CLIENT_CONNECTED": "info",
    }.get(status, "low")
    return {
        "id": check_id,
        "category": category,
        "status": status,
        "severity": severity,
        "evidence": evidence,
        "probable_cause": probable_cause,
        "next_step": next_step,
        **({"source_path": source_path} if isinstance(source_path, str) else {}),
        **({"source_paths": list(source_paths)} if isinstance(source_paths, (list, tuple)) else {}),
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




def _source_validation_findings():
    """Compile bounded Python source coverage without importing or writing bytecode."""
    findings = []
    targets = dict(SOURCE_VALIDATION_PATHS)
    # Discover additional project Python modules and tests so syntax failures
    # outside the original core allowlist can also become repair candidates.
    discovered = 0
    excluded = {".git", ".venv", "venv", "env", "node_modules", ".expo",
                "__pycache__", ".neha_backups", "backups", "models", "data"}
    for root_name in ("src", "tests"):
        scan_root = PROJECT_ROOT / root_name
        if not scan_root.is_dir() or scan_root.is_symlink():
            continue
        for candidate in sorted(scan_root.rglob("*.py")):
            try:
                relative = candidate.relative_to(PROJECT_ROOT).as_posix()
                parts = Path(relative).parts
                sensitive = ("auth", "security", "permission", "credential", "secret", "token", "approval")
                if any(part in excluded or part.startswith(".") for part in parts):
                    continue
                if any(any(token in part.lower() for token in sensitive) for part in parts):
                    continue
                if candidate.is_symlink() or not candidate.is_file():
                    continue
                candidate.resolve(strict=True).relative_to(PROJECT_ROOT.resolve())
            except (OSError, ValueError):
                continue
            if relative in targets.values():
                continue
            discovered += 1
            if discovered > 250:
                findings.append(_finding(
                    "source.discovery_limit", "Source Validation", "SOURCE_SCAN_LIMIT",
                    "Additional Python files were not scanned because the 250-file safety limit was reached.",
                    "The project contains more source files than the bounded scanner will inspect.",
                    "Narrow the source tree or review remaining files manually.",
                ))
                break
            import hashlib
            identity = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:16]
            targets["discovered." + identity] = relative

    for component, relative_path in targets.items():
        path = (PROJECT_ROOT / relative_path).resolve()
        try:
            path.relative_to(PROJECT_ROOT.resolve())
        except ValueError:
            findings.append(_finding(
                "source." + component, "Source Validation", "SOURCE_PATH_REJECTED",
                "The configured source path resolves outside the project directory.",
                "A diagnostic path is misconfigured.",
                "Review the fixed source allowlist before running diagnostics again.",
            ))
            continue
        try:
            if not path.is_file():
                continue  # The component-presence check reports missing files.
            size = path.stat().st_size
            if size > MAX_SOURCE_BYTES:
                findings.append(_finding(
                    "source." + component, "Source Validation", "SOURCE_TOO_LARGE",
                    "The source file exceeds the one-megabyte validation limit.",
                    "The file is outside the diagnostic parser's safe size bound.",
                    "Review this file manually; diagnostics did not load it into memory.",
                ))
                continue
            source = path.read_bytes()
            compile(source, str(path), "exec", dont_inherit=True)
            findings.append(_finding(
                "source." + component, "Source Validation", "SOURCE_VALID",
                "Python syntax compilation succeeded; no bytecode was written.",
                "No syntax error was detected.",
                "No action required.",
            ))
        except SyntaxError as error:
            line = error.lineno if isinstance(error.lineno, int) else "unknown"
            findings.append(_finding(
                "source." + component, "Source Validation", "SOURCE_SYNTAX_ERROR",
                f"Python syntax validation failed near line {line}; source text was withheld.",
                "The file contains a Python syntax error.",
                "Review the indicated line locally before proposing a change.",
                source_path=relative_path,
            ))
        except (OSError, UnicodeError, ValueError, TypeError):
            findings.append(_finding(
                "source." + component, "Source Validation", "SOURCE_UNREADABLE",
                "The source file could not be read or compiled safely.",
                "File access or source encoding prevented validation.",
                "Check the file locally; diagnostics did not modify it.",
                source_path=relative_path,
            ))
    return findings


def _automated_test_finding():
    """Run one reviewed, bounded unittest file without exposing test output."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(PROJECT_ROOT / "src"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    try:
        result = subprocess.run(
            CURATED_TEST_COMMAND,
            cwd=str(PROJECT_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=TEST_TIMEOUT_SECONDS,
            check=False,
            close_fds=True,
        )
    except FileNotFoundError:
        return _finding(
            "tests.repair_planner", "Automated Tests", "TEST_RUNNER_UNAVAILABLE",
            "The Python test runner could not be started; no installation was attempted.",
            "The configured Python executable is unavailable.",
            "Verify the backend Python environment before running this diagnostic again.",
        )
    except subprocess.TimeoutExpired:
        return _finding(
            "tests.repair_planner", "Automated Tests", "TEST_TIMEOUT",
            "The curated maintenance regression tests exceeded the 30-second limit; output was withheld.",
            "The test process may be stalled or the device may be under heavy load.",
            "Run the curated maintenance tests manually during maintenance; diagnostics did not modify project files.",
        )
    except Exception:
        return _finding(
            "tests.repair_planner", "Automated Tests", "TEST_ERROR",
            "The curated test command could not complete; internal details were withheld.",
            "The diagnostic test adapter encountered an execution error.",
            "Review the test adapter and run the curated test file manually.",
        )

    output = (result.stdout or "") + "\n" + (result.stderr or "")
    match = re.search(r"Ran (\d+) tests?", output)
    count = int(match.group(1)) if match else None
    if result.returncode == 0 and count is not None:
        return _finding(
            "tests.repair_planner", "Automated Tests", "TESTS_PASSED",
            f"The curated maintenance regression suite passed ({count} tests).",
            "No failure was detected by this limited test suite.",
            "No action required.",
        )
    if count is None:
        evidence = "The curated test command did not produce a recognizable unittest summary; detailed output was withheld."
    else:
        evidence = f"The curated maintenance regression suite failed ({count} tests run); detailed output was withheld."
    # Extract only project-relative source paths from traceback frames. Never
    # return assertion text, source lines, environment values or raw logs.
    candidate_paths = []
    for raw_path in re.findall(r'File "([^"]+)", line \d+', output):
        try:
            resolved = Path(raw_path).resolve(strict=True)
            relative = resolved.relative_to(PROJECT_ROOT.resolve()).as_posix()
            parts = relative.split("/")
            if (
                parts[0] != "src" or len(parts) < 2
                or any(part in {"", ".", ".."} or part.startswith(".") for part in parts)
                or any(any(token in part.lower() for token in (
                    "auth", "security", "permission", "credential", "secret", "token", "approval"
                )) for part in parts)
                or not relative.endswith((".py", ".pyi"))
                or not resolved.is_file()
            ):
                continue
            if relative not in candidate_paths:
                candidate_paths.append(relative)
            if len(candidate_paths) >= 5:
                break
        except (OSError, ValueError):
            continue
    return _finding(
        "tests.repair_planner", "Automated Tests", "TESTS_FAILED",
        evidence,
        "At least one assertion or test setup step failed in the curated suite.",
        "Review the identified source frames and test failure before proposing or approving any repair.",
        source_paths=candidate_paths,
    )


def run_diagnostics(mobile_client=None):
    """Run bounded, read-only checks and return a sanitized report."""
    started = time.time()
    findings = _runtime_findings() + _component_findings()
    findings.extend(_source_validation_findings())
    findings.append(_automated_test_finding())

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

    # This handshake proves only that the authenticated app sent a bounded
    # diagnostic ping. It does not prove UI rendering or accessibility health.
    if isinstance(mobile_client, dict):
        findings.append(_finding(
            "mobile.client",
            "Mobile App",
            "CLIENT_CONNECTED",
            "Authenticated mobile diagnostic ping received (platform: "
            + mobile_client["platform"] + ", app version: " + mobile_client["app_version"] + ").",
            "No issue indicated for app-to-backend connectivity.",
            "No action required for this connectivity check.",
        ))
    else:
        findings.append(_finding(
            "mobile.client",
            "Mobile App",
            "UNVERIFIED",
            "No authenticated mobile diagnostic handshake was supplied.",
            "The backend has no evidence that the app initiated this diagnostic request.",
            "Run diagnostics from the Android app to verify app-to-backend connectivity.",
        ))
    findings.append(_finding(
        "mobile.accessibility",
        "Android Accessibility",
        "UNVERIFIED",
        "The backend cannot inspect Android accessibility permissions or service state.",
        "No on-device accessibility permission check is included in this handshake.",
        "Verify accessibility status on-device; no permission state was read or changed.",
    ))

    counts = {}
    for item in findings:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    failed = sum(counts.get(status, 0) for status in ("MISSING", "AUTH_ERROR", "OFFLINE", "TIMEOUT", "UNAVAILABLE", "CHECK_ERROR", "TEST_TIMEOUT", "TESTS_FAILED", "TEST_ERROR", "SOURCE_SYNTAX_ERROR", "SOURCE_TOO_LARGE", "SOURCE_UNREADABLE", "SOURCE_PATH_REJECTED"))
    overall = "ISSUES_FOUND" if failed else ("REVIEW_REQUIRED" if counts.get("UNVERIFIED", 0) or counts.get("NOT_CONFIGURED", 0) or counts.get("TEST_RUNNER_UNAVAILABLE", 0) else "NO_ISSUES_DETECTED")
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
