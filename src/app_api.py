"""Localhost API for Neha chat, backend cloud memory, and approved actions."""
import json
import os
import base64
import binascii
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from .neha_gateway import NehaGateway
    from .request_orchestrator import RequestOrchestrator
    from . import chat_history
    from .cloud_memory import (
        NEHA_CLOUD_OWNER_ID, save_cloud_memory, load_cloud_memories,
        is_configured as is_cloud_memory_configured,
    )
    from .action_registry import build_default_action_manager, MOBILE_ACTION_URLS
    from .action_service_factory import build_authorized_action_service, ActionServiceConfigurationError
    from .authorized_action_service import AuthorizationError
    from .action_authorization import ApprovalStore
    from .control_plane.authorization import CentralAuthorizationService, CapabilityAuthorizationError
    from .control_plane.execution import CentralExecutionEngine
    from .local_owner_auth import LocalOwnerAuth, OwnerAccountError
    from .maintenance_session import MaintenanceSessionStore
    from .maintenance_health import collect_system_health, test_provider_inference
    from .maintenance_diagnostics import run_diagnostics
    from .maintenance.repair_engine import RepairEngine, RepairProposalError
    from .maintenance.approval import MaintenanceApprovalService, MaintenanceApprovalError
    from .maintenance.repair_executor import RepairExecutor, RepairExecutionError
    from .maintenance.history import MaintenanceHistoryStore
    from .maintenance.repair_planner import RepairPlanner, RepairPlanningError
    from .maintenance.automatic_repair import AutomaticRepairPlanner, AutomaticRepairPlanningError
    from .maintenance.automatic_repair_runner import AutomaticRepairRunner, AutomaticRepairRunError
    from .maintenance.openrouter_repair import OpenRouterRepairService, OpenRouterRepairError
    from .app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime
    from .control_plane.task_store import PersistentPendingPlanStore
    from .control_plane.execution_journal import PersistentExecutionJournal
    from .toolbox.runtime import ToolboxRuntime
    from .toolbox.response_interpreter import interpret_tool_result
except ImportError:
    from neha_gateway import NehaGateway
    from request_orchestrator import RequestOrchestrator
    import chat_history
    from cloud_memory import (
        NEHA_CLOUD_OWNER_ID, save_cloud_memory, load_cloud_memories,
        is_configured as is_cloud_memory_configured,
    )
    from action_registry import build_default_action_manager, MOBILE_ACTION_URLS
    from action_service_factory import build_authorized_action_service, ActionServiceConfigurationError
    from authorized_action_service import AuthorizationError
    from action_authorization import ApprovalStore
    from control_plane.authorization import CentralAuthorizationService, CapabilityAuthorizationError
    from control_plane.execution import CentralExecutionEngine
    from local_owner_auth import LocalOwnerAuth, OwnerAccountError
    from maintenance_session import MaintenanceSessionStore
    from maintenance_health import collect_system_health, test_provider_inference
    from maintenance_diagnostics import run_diagnostics
    from maintenance.repair_engine import RepairEngine, RepairProposalError
    from maintenance.approval import MaintenanceApprovalService, MaintenanceApprovalError
    from maintenance.repair_executor import RepairExecutor, RepairExecutionError
    from maintenance.history import MaintenanceHistoryStore
    from maintenance.repair_planner import RepairPlanner, RepairPlanningError
    from maintenance.automatic_repair import AutomaticRepairPlanner, AutomaticRepairPlanningError
    from maintenance.automatic_repair_runner import AutomaticRepairRunner, AutomaticRepairRunError
    from maintenance.openrouter_repair import OpenRouterRepairService, OpenRouterRepairError
    from app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime
    from control_plane.task_store import PersistentPendingPlanStore
    from control_plane.execution_journal import PersistentExecutionJournal
    from toolbox.runtime import ToolboxRuntime
    from toolbox.response_interpreter import interpret_tool_result

# Keep this API on loopback. Do not expose it to a LAN or public interface.
HOST = os.getenv("NEHA_API_HOST", "127.0.0.1")
PORT = 8765
gateway = NehaGateway()
owner_auth = LocalOwnerAuth(session_ttl_seconds=3600)
maintenance_sessions = MaintenanceSessionStore(idle_timeout_seconds=600)
_maintenance_repair_engine = RepairEngine()
_maintenance_repair_planner = RepairPlanner()
_maintenance_automatic_repair_planner = AutomaticRepairPlanner()
_maintenance_automatic_repair_runner = AutomaticRepairRunner(_maintenance_repair_engine.project_root)
_maintenance_openrouter_repair = OpenRouterRepairService(_maintenance_repair_engine.project_root)
_maintenance_repair_executor = RepairExecutor()
_maintenance_approval_service = MaintenanceApprovalService(ApprovalStore(ttl_seconds=120))
_maintenance_history = MaintenanceHistoryStore()
_maintenance_proposals = {}
_maintenance_proposals_lock = threading.RLock()


def _connector_permission_allowed(actor, permission):
    """Exact owner + environment allowlist; absent configuration denies."""
    raw = os.environ.get("NEHA_CONNECTOR_PERMISSIONS", "")
    allowed = {item.strip() for item in raw.split(",") if item.strip()}
    return (
        isinstance(actor, str)
        and actor == owner_auth.owner_id
        and isinstance(permission, str)
        and permission in allowed
    )


def _central_permission_allowed(actor, permission):
    """Central preflight over the existing exact, opt-in permission lists."""
    if not isinstance(actor, str) or actor != owner_auth.owner_id or not isinstance(permission, str):
        return False
    action_permissions = {
        item.strip() for item in os.environ.get("NEHA_ACTION_PERMISSIONS", "").split(",")
        if item.strip()
    }
    connector_permissions = {
        item.strip() for item in os.environ.get("NEHA_CONNECTOR_PERMISSIONS", "").split(",")
        if item.strip()
    }
    return permission in action_permissions or permission in connector_permissions


request_orchestrator = RequestOrchestrator(
    gateway=gateway,
    connector_runtime=AppConnectorRuntime(
        permission_checker=_connector_permission_allowed,
    ),
    screen_runtime=ScreenUnderstandingRuntime(
        allowed_packages=tuple(
            item.strip() for item in os.environ.get("NEHA_SCREEN_ALLOWED_PACKAGES", "").split(",")
            if item.strip()
        ),
    ),
)
_toolbox_runtime = ToolboxRuntime(request_orchestrator.toolbox_registry)
_action_service = None
_action_service_lock = threading.Lock()
# Pending plans survive backend restarts, but expire against wall-clock time.
# The store persists only validated plan metadata, never credentials or receipts.
_pending_chat_plans = PersistentPendingPlanStore()
_execution_journal = PersistentExecutionJournal()
_pending_chat_plans_lock = threading.Lock()
_PENDING_CHAT_PLAN_TTL_SECONDS = 120
_central_approvals = ApprovalStore(ttl_seconds=120)
_central_authorization = None
_central_authorization_auth = None
_central_execution_engine = None
_central_execution_engine_auth = None


def _cancel_plan_journal(owner_id, plan):
    """Record cancellation only for plan steps that are still pending."""
    plan_id = plan.get("plan_id") if isinstance(plan, dict) else None
    steps = plan.get("steps", []) if isinstance(plan, dict) else []
    if not isinstance(plan_id, str) or not isinstance(steps, list):
        return
    for index, step in enumerate(steps):
        action = (
            step.get("action") or step.get("tool_id")
            if isinstance(step, dict) else None
        )
        try:
            _execution_journal.record(
                owner_id, f"{plan_id}:{index}", "cancelled",
                action=action if isinstance(action, str) else None,
            )
        except (ValueError, OSError):
            # A task that already advanced is not rewritten as cancelled.
            # A journal I/O failure must not trigger or repeat the action.
            continue


def get_central_authorization():
    global _central_authorization, _central_authorization_auth
    if _central_authorization is None or _central_authorization_auth is not owner_auth:
        _central_authorization = CentralAuthorizationService(
            owner_id=owner_auth.owner_id,
            session_verifier=owner_auth.verify_session,
            capability_registry=request_orchestrator.capability_registry,
            permission_checker=_central_permission_allowed,
            approval_store=_central_approvals,
        )
        _central_authorization_auth = owner_auth
    return _central_authorization


def _execute_app_connector(*, descriptor, arguments, owner_id):
    """Execute a registered connector only after central authorization consumed its receipt."""
    app_id = descriptor.get("app_id")
    canonical_id = descriptor.get("capability_id")
    prefix = "app." + app_id + "." if isinstance(app_id, str) else ""
    if not prefix or not isinstance(canonical_id, str) or not canonical_id.startswith(prefix):
        return {
            "status": "failed",
            "message": "Connector capability metadata is invalid.",
            "data": {"verification": "not_performed"},
        }

    local_capability_id = canonical_id[len(prefix):]
    result = request_orchestrator.execute_app_capability(
        app_id,
        local_capability_id,
        arguments,
        actor=owner_id,
        owner_approved=True,
    )
    if not isinstance(result, dict):
        return {
            "status": "failed",
            "message": "Connector returned an invalid result.",
            "data": {"verification": "not_performed"},
        }

    connector_status = result.get("status")
    verification = result.get("verification", "not_performed")
    if connector_status == "completed" and verification == "verified":
        status = "completed"
    elif connector_status == "unverified":
        status = "unverified"
    elif connector_status in {"not_found", "unsupported"}:
        status = "unsupported"
    else:
        status = "failed"
    return {
        "status": status,
        "message": result.get("message") if isinstance(result.get("message"), str) else "Connector execution failed safely.",
        "data": {
            "verification": verification,
            "connector_status": connector_status,
            "app_id": app_id,
            "capability_id": local_capability_id,
        },
    }


def _execute_builtin_action(*, descriptor, arguments, owner_id):
    """Run a built-in only after the central engine has consumed its receipt."""
    action = descriptor.get("legacy_action")
    if not isinstance(action, str) or not action:
        return {
            "status": "failed",
            "message": "Built-in capability metadata is invalid.",
            "data": {"verification": "not_performed"},
        }
    try:
        service = get_action_service()
        service._find_action(action)
        clean_arguments = service._validate_arguments(action, arguments)
        result = service._bridge.execute(
            action, arguments=clean_arguments, actor=owner_id, approved=True,
        )
        payload = result.to_dict() if hasattr(result, "to_dict") else result
        if not isinstance(payload, dict):
            raise ValueError("Action engine returned an invalid result.")
    except Exception:
        return {
            "status": "failed",
            "message": "Built-in action failed safely.",
            "data": {"action": action, "verification": "not_performed"},
        }

    raw_status = payload.get("status")
    if raw_status == "handoff_required":
        status = "handoff_required"
    elif raw_status == "executed_unverified":
        status = "unverified"
    else:
        status = "failed"
    data = {
        "action": action,
        "verification": payload.get("verification", "not_performed"),
        "request_id": payload.get("request_id"),
        "legacy_status": payload.get("status"),
    }
    if raw_status in {"handoff_required", "executed_unverified"} and action in MOBILE_ACTION_URLS:
        data["launch_url"] = MOBILE_ACTION_URLS[action]
    if raw_status in {"handoff_required", "executed_unverified"} and action == "send_sms":
        data["sms_payload"] = clean_arguments
    return {
        "status": status,
        "message": payload.get("message") if isinstance(payload.get("message"), str) else "Action execution failed safely.",
        "data": data,
    }


def _execute_python(*, descriptor, arguments, owner_id):
    """Route Python execution by trusted source metadata, never model handler data."""
    if descriptor.get("source") == "toolbox":
        try:
            tool_id = descriptor.get("capability_id")
            return _toolbox_runtime.execute(tool_id, dict(arguments))
        except Exception:
            return {
                "status": "failed",
                "message": "Toolbox handler failed safely.",
                "data": {"verification": "not_performed"},
            }
    if descriptor.get("source") == "builtin":
        return _execute_builtin_action(
            descriptor=descriptor, arguments=arguments, owner_id=owner_id,
        )
    return {
        "status": "unsupported",
        "message": "Python execution source is not trusted.",
        "data": {"verification": "not_performed"},
    }


def _execute_toolbox_request(token, tool_id, arguments):
    """Execute an explicitly confirmed Toolbox step through central policy."""
    descriptor = request_orchestrator.capability_registry.get(tool_id)
    if descriptor.get("source") != "toolbox" or not _toolbox_runtime.supports(tool_id):
        return {"success": False, "status": "action_unavailable", "tool_id": tool_id,
                "message": "This Toolbox handler is not trusted or enabled."}
    approval_token = None
    if get_central_authorization()._requires_approval(descriptor):
        approval = get_central_authorization().request_approval(
            token, tool_id, arguments, owner_confirmed=True,
        )
        approval_token = approval["approval_token"]
    outcome = get_execution_engine().execute(
        token, tool_id, arguments,
        target=descriptor.get("execution_target"),
        approval_token=approval_token,
    )
    result = outcome.to_dict()
    response_status = (
        "executed_unverified"
        if outcome.status in {"unverified", "timed_out"}
        else outcome.status
    )
    return {
        "success": outcome.status == "completed",
        "status": response_status,
        "execution_status": outcome.status,
        "tool_id": tool_id,
        "message": outcome.message,
        "data": dict(outcome.data),
        "verification": outcome.data.get(
            "verification",
            "verified" if outcome.status == "completed" else "unverified",
        ),
    }


def _request_builtin_approval(token, action, arguments):
    """Validate legacy action details, then issue a canonical one-time receipt."""
    service = get_action_service()
    service._find_action(action)
    service._validate_arguments(action, arguments)
    capability_id = _builtin_capability_id(action)
    approval = get_central_authorization().request_approval(
        token, capability_id, arguments, owner_confirmed=True,
    )
    return {
        "success": True,
        "approval_token": approval["approval_token"],
        "expires_in_seconds": approval["expires_in_seconds"],
        "action": action,
        "capability_id": capability_id,
    }


def _execute_builtin_action_request(token, action, arguments, approval_token):
    """Execute a built-in through the same central authorization/dispatch path."""
    service = get_action_service()
    try:
        service._find_action(action)
    except ValueError as exc:
        return {"success": False, "status": "action_unavailable", "action": action, "message": str(exc)}
    try:
        service._validate_arguments(action, arguments)
    except ValueError as exc:
        return {"success": False, "status": "invalid_arguments", "action": action, "message": str(exc)}
    capability_id = _builtin_capability_id(action)
    outcome = get_execution_engine().execute(
        token, capability_id, arguments,
        target="android", approval_token=approval_token,
    )
    result = outcome.to_dict()
    data = result.get("data", {})
    if outcome.status in {"unverified", "handoff_required"}:
        response = {
            "success": False,
            "status": (
                "handoff_required" if outcome.status == "handoff_required"
                else "executed_unverified"
            ),
            "action": data.get("action", action),
            "message": outcome.message,
            "verification": data.get("verification", "not_performed"),
        }
        if data.get("launch_url"):
            response["launch_url"] = data["launch_url"]
        if data.get("sms_payload"):
            response["sms_payload"] = data["sms_payload"]
        return response
    return {
        "success": False,
        "status": (
            data.get("legacy_status")
            if isinstance(data.get("legacy_status"), str)
            and data.get("legacy_status") not in {"executed_unverified"}
            else outcome.status
        ),
        "action": action,
        "message": outcome.message,
    }


def get_execution_engine():
    """Return the single central execution engine bound to the current owner session authority."""
    global _central_execution_engine, _central_execution_engine_auth
    if _central_execution_engine is None or _central_execution_engine_auth is not owner_auth:
        _central_execution_engine = CentralExecutionEngine(
            authorization_service=get_central_authorization(),
            adapters={
                "app_connector": _execute_app_connector,
                "android": _execute_builtin_action,
                "python": _execute_python,
            },
        )
        _central_execution_engine_auth = owner_auth
    return _central_execution_engine


def _builtin_capability_id(action):
    normalized = action.strip().lower() if isinstance(action, str) else ""
    for item in request_orchestrator.list_capabilities():
        if item.get("source") == "builtin" and item.get("legacy_action") == normalized:
            return item["capability_id"]
    raise ValueError("This action has no registered central capability.")


def _is_confirmation(message):
    return message.strip().lower().rstrip(".!?") in {
        "yes", "yes please", "yeah", "yep", "confirm", "confirmed",
        "go ahead", "do it", "proceed", "okay", "ok", "sure",
    }


def _is_cancellation(message):
    return message.strip().lower().rstrip(".!?") in {
        "no", "no thanks", "cancel", "stop", "don't", "do not",
    }


def _validate_chat_plan(service, steps):
    """Validate every proposed step against its trusted source before execution."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
        raise ValueError("The proposed action plan is invalid.")
    validated = []
    for step in steps:
        if not isinstance(step, dict):
            raise ValueError("The proposed action plan is invalid.")
        arguments = step.get("arguments", {})
        tool_id = step.get("tool_id")
        if isinstance(tool_id, str) and tool_id:
            try:
                descriptor = request_orchestrator.capability_registry.get(tool_id)
            except KeyError:
                raise ValueError("The proposed capability is not registered.") from None
            if descriptor.get("source") == "toolbox":
                if not _toolbox_runtime.supports(tool_id):
                    raise ValueError("This Toolbox handler is not trusted or enabled.")
                request_orchestrator.capability_registry.validate_toolbox_arguments(
                    tool_id, arguments,
                )
                validated.append({
                    "tool_id": tool_id,
                    "target": descriptor.get("execution_target"),
                    "arguments": dict(arguments),
                    "source": "toolbox",
                    "response_policy": _toolbox_runtime.registry.get(tool_id).response_policy,
                })
                continue
        action = step.get("legacy_action", step.get("action"))
        service._find_action(action)
        clean_arguments = service._validate_arguments(action, arguments)
        item = {"action": action, "arguments": clean_arguments}
        if isinstance(tool_id, str) and tool_id:
            item["tool_id"] = tool_id
        validated.append(item)
    if len(validated) > 1 and any(item.get("action") == "send_sms" for item in validated):
        raise ValueError("SMS composer handoff must be a separate, single-step request.")
    return validated


def get_action_service():
    global _action_service
    if _action_service is not None:
        return _action_service
    with _action_service_lock:
        if _action_service is None:
            _action_service = build_authorized_action_service(
                build_default_action_manager(mobile_url_launch=True), owner_auth=owner_auth,
                approval_store=_central_approvals
            )
    return _action_service


class NehaAPIHandler(BaseHTTPRequestHandler):
    def send_json(self, status, data):
        body = json.dumps(data).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "http://localhost:8081")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # The mobile client may cancel a timed-out request. Its socket is
            # already gone, so attempting to send a second error response only
            # creates another BrokenPipeError.
            return False
        return True

    def access_token(self):
        header = self.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        return token.strip() if scheme.lower() == "bearer" and token.strip() else None

    def require_owner(self):
        return owner_auth.verify_session(self.access_token())

    def read_payload(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            raise ValueError("Invalid request size")
        max_length = 17_000_000 if self.path == "/screen/analyse" else 100_000
        if not 0 < length <= max_length:
            raise ValueError("Invalid request size")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Invalid request body")
        return payload

    def do_OPTIONS(self):
        self.send_json(200, {"ok": True})

    def do_GET(self):
        if self.path == "/maintenance/repair/proposals":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                with _maintenance_proposals_lock:
                    entries = list(_maintenance_proposals.values())
                proposals = [
                    _maintenance_approval_service.review_payload(item["proposal"].to_dict())
                    for item in entries
                    if item.get("owner_id") == owner["id"] and time.time() - item.get("created_at", 0) <= 600
                ]
                self.send_json(200, {"success": True, "proposals": proposals})
            except Exception:
                self.send_json(503, {"success": False, "error": "Repair proposals are unavailable"})
            return
        if self.path == "/maintenance/history":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                self.send_json(200, {"success": True, "events": _maintenance_history.list_for_owner(owner["id"])})
            except Exception:
                self.send_json(503, {"success": False, "error": "Maintenance history is unavailable"})
            return
        if self.path == "/maintenance/health":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                self.send_json(200, collect_system_health())
            except Exception:
                self.send_json(503, {"success": False, "error": "System health checks are temporarily unavailable"})
            return
        if self.path == "/maintenance/session":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            self.send_json(200, {
                "success": True,
                "expires_in": maintenance_sessions.idle_timeout_seconds,
            })
            return
        if self.path == "/chat/history":
            try:
                owner_auth.verify_session(self.access_token())
                history = chat_history.load_history()
                self.send_json(200, {"success": True, "history": history})
            except AuthorizationError:
                self.send_json(401, {"success": False, "error": "Login required"})
            except Exception:
                self.send_json(500, {"success": False, "error": "Chat history could not be loaded"})
            return
        if self.path == "/health":
            # Keep liveness separate from chat readiness.
            checks = {
                "gateway_initialized": gateway is not None,
                "chat_orchestrator_initialized": (
                    request_orchestrator is not None
                    and callable(getattr(request_orchestrator, "handle", None))
                ),
            }
            ready = all(checks.values())
            self.send_json(200, {
                "ok": True,
                "ready": ready,
                "status": "ready" if ready else "not_ready",
                "checks": checks,
                "service": "Neha API",
                "cloud_memory_configured": is_cloud_memory_configured(),
            })
            return
        if self.path == "/execution/history":
            try:
                owner = owner_auth.verify_session(self.access_token())
                events = _execution_journal.list_for_owner(owner["id"])
                self.send_json(200, {"success": True, "events": events})
            except AuthorizationError:
                self.send_json(401, {"success": False, "error": "Login required"})
            except Exception:
                self.send_json(500, {"success": False, "error": "Execution history could not be loaded"})
            return
        if self.path == "/capabilities":
            try:
                if not owner_auth.verify_session(self.access_token()):
                    self.send_json(401, {"success": False, "error": "Login required"})
                    return
                capabilities = request_orchestrator.list_capabilities()
                if not isinstance(capabilities, list):
                    raise ValueError("Capability catalogue returned an invalid result.")
                self.send_json(200, {
                    "success": True,
                    "capabilities": capabilities,
                    "count": len(capabilities),
                    "sources": {
                        "builtin": sum(1 for item in capabilities if item.get("source") == "builtin"),
                        "app_connector": sum(1 for item in capabilities if item.get("source") == "app_connector"),
                    },
                })
            except Exception:
                self.send_json(500, {"success": False, "error": "Could not list capabilities"})
            return
        if self.path == "/connectors":
            try:
                if not owner_auth.verify_session(self.access_token()):
                    self.send_json(401, {"success": False, "error": "Login required"})
                    return
                self.send_json(200, {
                    "success": True,
                    "apps": request_orchestrator.list_connected_apps(),
                })
            except Exception:
                self.send_json(500, {"success": False, "error": "Could not list app connectors"})
            return
        if self.path == "/actions":
            try:
                token = self.access_token()
                if not owner_auth.verify_session(token):
                    self.send_json(401, {"success": False, "error": "Login required"})
                    return
                service = get_action_service()
                self.send_json(200, {"success": True, "actions": service.list_actions(token)})
            except AuthorizationError:
                self.send_json(401, {"success": False, "error": "Login required"})
            except (ActionServiceConfigurationError, OwnerAccountError):
                self.send_json(503, {"success": False, "error": "Neha action service is not configured"})
            except Exception:
                self.send_json(500, {"success": False, "error": "Could not list actions"})
            return
        self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        request_started = time.perf_counter()
        if self.path == "/maintenance/auth/challenge":
            try:
                self.send_json(200, {"success": True, **owner_auth.create_challenge()})
            except OwnerAccountError:
                self.send_json(503, {"success": False, "error": "Owner challenge is not configured"})
            return
        if self.path == "/maintenance/auth/verify":
            try:
                payload = self.read_payload()
                valid = owner_auth.verify_challenge(
                    payload.get("challenge_id"), payload.get("answer"),
                )
                if not valid:
                    self.send_json(401, {"success": False, "error": "Invalid or expired challenge"})
                    return
                session = maintenance_sessions.issue(owner_auth.owner_id)
                self.send_json(200, {"success": True, **session})
            except OwnerAccountError:
                self.send_json(503, {"success": False, "error": "Owner challenge is not configured"})
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                self.send_json(400, {"success": False, "error": "Invalid maintenance challenge request"})
            return
        if self.path == "/maintenance/auth/logout":
            revoked = maintenance_sessions.revoke(self.access_token())
            self.send_json(200 if revoked else 401, {"success": bool(revoked)})
            return
        if self.path == "/maintenance/repair/proposals":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                payload = self.read_payload()
                proposal = _maintenance_repair_engine.prepare_proposal(
                    issue_id=payload.get("issue_id"), title=payload.get("title"),
                    why=payload.get("why"), how=payload.get("how"),
                    critical_outcomes=payload.get("critical_outcomes"),
                    affected_files=payload.get("affected_files"), patch=payload.get("patch"),
                    verification_steps=payload.get("verification_steps"),
                    recovery_plan=payload.get("recovery_plan"),
                )
                with _maintenance_proposals_lock:
                    if len(_maintenance_proposals) >= 30:
                        _maintenance_proposals.pop(next(iter(_maintenance_proposals)), None)
                    _maintenance_proposals[proposal.proposal_id] = {
                        "owner_id": owner["id"], "created_at": time.time(), "proposal": proposal,
                    }
                review = _maintenance_approval_service.review_payload(proposal.to_dict())
                _maintenance_history.append(owner["id"], {
                    "proposal_id": proposal.proposal_id, "proposal_digest": proposal.proposal_digest,
                    "risk_level": proposal.risk_level, "status": "PROPOSAL_CREATED",
                    "affected_files": list(proposal.affected_files), "detail": proposal.title,
                })
                self.send_json(200, {"success": True, "proposal": review})
            except (RepairProposalError, MaintenanceApprovalError, ValueError, TypeError) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(503, {"success": False, "error": "Repair proposal could not be prepared safely"})
            return
        if self.path == "/maintenance/repair/ai/status":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            self.send_json(200, {
                "success": True,
                "provider": "openrouter",
                "configured": _maintenance_openrouter_repair.configured(),
                "model": _maintenance_openrouter_repair.model(),
                "role": "repair_only",
                "chat_providers_unchanged": True,
            })
            return
        if self.path == "/maintenance/repair/ai/preview":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                payload = self.read_payload()
                # Preview reads and fingerprints only the exact allowlisted files.
                # It does not contact OpenRouter or transmit source.
                preview = _maintenance_openrouter_repair.create_preview(
                    owner["id"],
                    issue_summary=payload.get("issue_summary"),
                    selected_files=payload.get("selected_files"),
                    diagnostic_facts=payload.get("diagnostic_facts", []),
                )
                self.send_json(200, preview)
            except (OpenRouterRepairError, ValueError, TypeError) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(503, {"success": False, "error": "Repair sharing preview could not be prepared safely"})
            return
        if self.path == "/maintenance/repair/ai/generate":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                payload = self.read_payload()
                # The service rejects missing/false consent before making any network call.
                generated = _maintenance_openrouter_repair.generate(
                    owner["id"],
                    preview_id=payload.get("preview_id"),
                    sharing_digest=payload.get("sharing_digest"),
                    share_with_provider=payload.get("share_with_provider"),
                )
                proposal = _maintenance_repair_engine.prepare_proposal(
                    issue_id=generated.get("issue_id"),
                    title=generated.get("title"),
                    why=generated.get("why"),
                    how=generated.get("how"),
                    critical_outcomes=generated.get("critical_outcomes"),
                    affected_files=generated.get("affected_files"),
                    patch=generated.get("patch"),
                    verification_steps=generated.get("verification_steps"),
                    recovery_plan=generated.get("recovery_plan"),
                )
                with _maintenance_proposals_lock:
                    if len(_maintenance_proposals) >= 30:
                        _maintenance_proposals.pop(next(iter(_maintenance_proposals)), None)
                    _maintenance_proposals[proposal.proposal_id] = {
                        "owner_id": owner["id"], "created_at": time.time(), "proposal": proposal,
                    }
                review = _maintenance_approval_service.review_payload(proposal.to_dict())
                _maintenance_history.append(owner["id"], {
                    "proposal_id": proposal.proposal_id,
                    "proposal_digest": proposal.proposal_digest,
                    "risk_level": proposal.risk_level,
                    "status": "AI_PROPOSAL_CREATED",
                    "affected_files": list(proposal.affected_files),
                    "detail": "OpenRouter repair proposal generated after explicit source-sharing consent.",
                })
                self.send_json(200, {
                    "success": True, "provider": "openrouter",
                    "proposal": review,
                    "message": "Proposal created. Review the exact patch and risk before any separate approval.",
                })
            except (OpenRouterRepairError, RepairProposalError, MaintenanceApprovalError, ValueError, TypeError) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(503, {"success": False, "error": "AI repair proposal could not be prepared safely"})
            return
        if self.path == "/maintenance/repair/approve":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                payload = self.read_payload()
                proposal_id = payload.get("proposal_id")
                with _maintenance_proposals_lock:
                    entry = _maintenance_proposals.get(proposal_id)
                if not isinstance(entry, dict) or entry.get("owner_id") != owner["id"] or time.time() - entry.get("created_at", 0) > 600:
                    self.send_json(404, {"success": False, "error": "Proposal is missing, expired or belongs to another owner"})
                    return
                proposal = entry["proposal"]
                result = _maintenance_approval_service.request_approval(
                    proposal.to_dict(), owner["id"], payload.get("confirmation"),
                )
                _maintenance_history.append(owner["id"], {
                    "proposal_id": proposal.proposal_id, "proposal_digest": proposal.proposal_digest,
                    "risk_level": proposal.risk_level, "status": "OWNER_APPROVED",
                    "affected_files": list(proposal.affected_files), "detail": "Single-use approval issued; expires in 120 seconds.",
                })
                self.send_json(200, result)
            except (MaintenanceApprovalError, ValueError, TypeError) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(503, {"success": False, "error": "Approval could not be issued safely"})
            return
        if self.path == "/maintenance/repair/execute":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            entry = None
            try:
                payload = self.read_payload()
                proposal_id = payload.get("proposal_id")
                with _maintenance_proposals_lock:
                    entry = _maintenance_proposals.get(proposal_id)
                if not isinstance(entry, dict) or entry.get("owner_id") != owner["id"] or time.time() - entry.get("created_at", 0) > 600:
                    self.send_json(404, {"success": False, "error": "Proposal is missing, expired or belongs to another owner"})
                    return
                def verify_repair(paths):
                    """Run fixed, bounded project checks; never execute proposal-supplied commands."""
                    import subprocess
                    import sys

                    project_root = _maintenance_repair_engine.project_root
                    python_paths = [
                        project_root / item for item in paths
                        if item.endswith((".py", ".pyi"))
                    ]
                    mobile_paths = [
                        item for item in paths
                        if item.endswith((".ts", ".tsx", ".js", ".jsx"))
                    ]

                    for source_path in python_paths:
                        try:
                            source = source_path.read_bytes()
                            compile(source, str(source_path), "exec")
                        except (OSError, SyntaxError, UnicodeError) as exc:
                            return {
                                "success": False,
                                "reason": "Python syntax validation failed: " + str(exc)[:1000],
                            }

                    if python_paths:
                        # The complete repository suite is a fixed verification command.
                        # A timeout or missing test runner fails closed and triggers rollback.
                        try:
                            result = subprocess.run(
                                [sys.executable, "-m", "pytest", "-q"],
                                cwd=str(project_root), capture_output=True,
                                text=True, timeout=180, shell=False,
                            )
                        except (OSError, subprocess.TimeoutExpired) as exc:
                            return {
                                "success": False,
                                "reason": "Python regression suite could not complete: " + str(exc)[:1000],
                            }
                        if result.returncode != 0:
                            output = (result.stdout or "") + "\\n" + (result.stderr or "")
                            return {
                                "success": False,
                                "reason": "Python regression suite failed: " + output[-3000:],
                            }

                    if mobile_paths:
                        tsc = project_root / "neha-mobile" / "node_modules" / ".bin" / "tsc"
                        if not tsc.is_file():
                            return {"success": False, "reason": "Local TypeScript compiler is unavailable; rollback required."}
                        try:
                            result = subprocess.run(
                                [str(tsc), "--noEmit"],
                                cwd=str(project_root / "neha-mobile"),
                                capture_output=True, text=True, timeout=180, shell=False,
                            )
                        except (OSError, subprocess.TimeoutExpired) as exc:
                            return {
                                "success": False,
                                "reason": "Mobile type-check could not complete: " + str(exc)[:1000],
                            }
                        if result.returncode != 0:
                            return {"success": False, "reason": (result.stderr or result.stdout)[-3000:]}

                    return {
                        "success": True,
                        "checked_python_files": len(python_paths),
                        "python_regression_suite": bool(python_paths),
                        "checked_mobile_project": bool(mobile_paths),
                    }
                result = _maintenance_repair_executor.execute(
                    entry["proposal"], approval_service=_maintenance_approval_service,
                    approval_token=payload.get("approval_token"), owner_id=owner["id"],
                    verification_runner=verify_repair,
                )
                _maintenance_history.append(owner["id"], {
                    "proposal_id": entry["proposal"].proposal_id,
                    "proposal_digest": entry["proposal"].proposal_digest,
                    "risk_level": entry["proposal"].risk_level, "status": result["status"],
                    "backup_id": result.get("backup_id", ""),
                    "affected_files": list(entry["proposal"].affected_files),
                    "detail": "Repair applied and verification passed.",
                })
                with _maintenance_proposals_lock:
                    _maintenance_proposals.pop(proposal_id, None)
                self.send_json(200, result)
            except (RepairExecutionError, ValueError, TypeError) as exc:
                try:
                    proposal = entry.get("proposal") if isinstance(entry, dict) else None
                    if proposal:
                        _maintenance_history.append(owner["id"], {
                            "proposal_id": proposal.proposal_id, "proposal_digest": proposal.proposal_digest,
                            "risk_level": proposal.risk_level, "status": "FAILED_OR_ROLLED_BACK",
                            "affected_files": list(proposal.affected_files), "detail": str(exc),
                        })
                except Exception:
                    pass
                self.send_json(409, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(503, {"success": False, "error": "Repair failed safely; inspect maintenance history and verify the working tree"})
            return
        if self.path == "/maintenance/diagnostics/run":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                content_length = int(self.headers.get("Content-Length", "0") or "0")
                payload = self.read_payload() if content_length else {}
                mobile_client = None
                if payload:
                    allowed = {"platform", "app_version", "client_state", "protocol_version"}
                    if not isinstance(payload, dict) or set(payload) != allowed:
                        self.send_json(400, {"success": False, "error": "Invalid mobile diagnostic payload"})
                        return
                    platform_name = payload.get("platform")
                    app_version = payload.get("app_version")
                    client_state = payload.get("client_state")
                    protocol_version = payload.get("protocol_version")
                    valid_version = (
                        isinstance(app_version, str) and 1 <= len(app_version) <= 32
                        and all(char.isalnum() or char in ".+-" for char in app_version)
                    )
                    if (
                        platform_name not in ("android", "ios", "web")
                        or not valid_version
                        or client_state != "foreground"
                        or type(protocol_version) is not int or protocol_version != 1
                    ):
                        self.send_json(400, {"success": False, "error": "Unsupported mobile diagnostic payload"})
                        return
                    mobile_client = {
                        "platform": platform_name,
                        "app_version": app_version,
                    }
                report = (
                    run_diagnostics(mobile_client=mobile_client)
                    if mobile_client is not None
                    else run_diagnostics()
                )
                self.send_json(200, report)
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                self.send_json(400, {"success": False, "error": "Invalid diagnostics request"})
            except Exception:
                self.send_json(503, {"success": False, "error": "Diagnostics could not be completed safely"})
            return
        if self.path == "/maintenance/repair/automatic/run":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                # A fresh read-only scan precedes the only no-approval action:
                # removal of generated Python bytecode caches.
                report = run_diagnostics()
                plan = _maintenance_automatic_repair_planner.plan(report)
                result = _maintenance_automatic_repair_runner.run()
                status = "SAFE_AUTO_REPAIR_COMPLETED" if result["success"] else "SAFE_AUTO_REPAIR_PARTIAL"
                removed = result["actions"][0].get("removed_paths", [])
                _maintenance_history.append(owner["id"], {
                    "proposal_id": "automatic-cache-cleanup",
                    "risk_level": "low",
                    "status": status,
                    "affected_files": removed[:20],
                    "detail": (
                        "Automatic safe maintenance removed generated Python bytecode caches."
                        if result["success"] else
                        "Automatic safe maintenance completed with cache cleanup failures."
                    ),
                })
                self.send_json(200, {
                    "success": result["success"],
                    "diagnostics": {
                        "overall_status": report.get("overall_status"),
                        "summary": report.get("summary", {}),
                    },
                    "repair_plan": plan,
                    "automatic_result": result,
                    "message": (
                        "Safe automatic maintenance completed. Source code was not modified."
                        if result["success"] else
                        "Safe maintenance was only partially completed. Review the failed paths."
                    ),
                })
            except (AutomaticRepairPlanningError, AutomaticRepairRunError, ValueError, TypeError):
                self.send_json(400, {"success": False, "error": "Automatic maintenance could not complete safely"})
            except Exception:
                self.send_json(503, {"success": False, "error": "Automatic maintenance failed safely"})
            return
        if self.path == "/maintenance/repair/automatic/plan":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                report = run_diagnostics()
                plan = _maintenance_automatic_repair_planner.plan(report)
                self.send_json(200, {
                    **plan,
                    "diagnostics": {
                        "overall_status": report.get("overall_status"),
                        "summary": report.get("summary", {}),
                        "completed_at": report.get("completed_at"),
                    },
                })
            except (AutomaticRepairPlanningError, ValueError, TypeError):
                self.send_json(400, {"success": False, "error": "Diagnostic findings could not be converted into a safe automatic maintenance plan"})
            except Exception:
                self.send_json(503, {"success": False, "error": "Automatic maintenance planning failed safely"})
            return
        if self.path == "/maintenance/repair/automatic/preview":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                report = run_diagnostics()
                plan = _maintenance_automatic_repair_planner.plan(report)
                paths = plan["candidate_files"]
                if not paths:
                    self.send_json(200, {
                        "success": True, "preview_available": False, "plan": plan,
                        "message": "No eligible source-code findings were detected. No provider was contacted.",
                    })
                    return
                facts = [
                    item["finding_id"] + ": " + item["status"]
                    for item in plan["items"]
                    if item["state"] == "AI_REPAIR_CANDIDATE"
                ][:10]
                preview = _maintenance_openrouter_repair.create_preview(
                    owner["id"],
                    issue_summary="Review the automatically identified source validation failures. Propose the smallest safe patch; do not change unrelated behavior.",
                    selected_files=paths,
                    diagnostic_facts=facts,
                )
                self.send_json(200, {
                    "success": True, "preview_available": True,
                    "plan": plan, "preview": preview,
                    "message": "Local source preview prepared. No source has been sent to OpenRouter.",
                })
            except (AutomaticRepairPlanningError, OpenRouterRepairError, ValueError, TypeError) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(503, {"success": False, "error": "Automatic repair preview could not be prepared safely"})
            return
        if self.path == "/maintenance/repair/plan":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                report = run_diagnostics()
                plan = _maintenance_repair_planner.plan(report)
                self.send_json(200, {
                    **plan,
                    "diagnostics": {
                        "overall_status": report.get("overall_status"),
                        "summary": report.get("summary", {}),
                        "completed_at": report.get("completed_at"),
                    },
                })
            except (RepairPlanningError, ValueError, TypeError):
                self.send_json(400, {"success": False, "error": "Diagnostic findings could not be converted into a safe repair plan"})
            except Exception:
                self.send_json(503, {"success": False, "error": "Repair planning failed safely"})
            return
        if self.path == "/maintenance/health/inference":
            owner = maintenance_sessions.verify(self.access_token())
            if not owner:
                self.send_json(401, {"success": False, "error": "Maintenance session expired or invalid"})
                return
            try:
                payload = self.read_payload()
                provider = payload.get("provider")
                if provider not in ("gemini", "groq"):
                    self.send_json(400, {"success": False, "error": "Choose Gemini or Groq."})
                    return
                result = test_provider_inference(provider)
                status = 200 if result["status"] == "ONLINE" else 503
                self.send_json(status, {"success": result["status"] == "ONLINE", "provider": provider, **result})
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                self.send_json(400, {"success": False, "error": "Invalid inference test request"})
            except Exception:
                self.send_json(503, {"success": False, "error": "Inference test could not be completed safely"})
            return
        if self.path == "/auth/challenge":
            try:
                self.send_json(200, {"success": True, **owner_auth.create_challenge()})
            except OwnerAccountError:
                self.send_json(503, {"success": False, "error": "Owner login is not configured"})
            return
        if self.path == "/auth/login":
            try:
                payload = self.read_payload()
                result = owner_auth.login_challenge(payload.get("challenge_id"), payload.get("answer"))
                if not result:
                    self.send_json(401, {"success": False, "error": "Invalid or expired challenge"})
                    return
                self.send_json(200, {"success": True, **result})
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                self.send_json(400, {"success": False, "error": "Invalid login request"})
            except OwnerAccountError:
                self.send_json(503, {"success": False, "error": "Owner login is not configured"})
            return
        if self.path == "/auth/logout":
            token = self.access_token()
            revoked = owner_auth.logout(token)
            self.send_json(200 if revoked else 401, {"success": bool(revoked)})
            return
        allowed = (
            "/chat", "/chat/approve", "/chat/cancel", "/chat/history", "/chat/compact", "/memory/save", "/memory/load",
            "/actions/approve", "/actions/execute",
            "/connectors/connect", "/connectors/disconnect",
            "/connectors/approve", "/connectors/execute", "/screen/analyse", "/execution/feedback",
        )
        if self.path not in allowed:
            self.send_json(404, {"error": "Not found"})
            return
        token = self.access_token()
        if not owner_auth.verify_session(token):
            self.send_json(401, {"success": False, "error": "Login required"})
            return
        try:
            payload = self.read_payload()
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self.send_json(400, {"error": "Invalid JSON request"})
            return

        if self.path == "/screen/analyse":
            encoded = payload.get("image_base64")
            package_name = payload.get("package_name")
            captured_at = payload.get("captured_at")
            width, height = payload.get("screen_width"), payload.get("screen_height")
            if not isinstance(encoded, str) or len(encoded) > 16 * 1024 * 1024:
                self.send_json(400, {"success": False, "error": "A valid screenshot is required"})
                return
            if not isinstance(package_name, str) or not isinstance(captured_at, (int, float)) or isinstance(captured_at, bool):
                self.send_json(400, {"success": False, "error": "Invalid screen metadata"})
                return
            if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
                self.send_json(400, {"success": False, "error": "Invalid screen dimensions"})
                return
            try:
                image_bytes = base64.b64decode(encoded, validate=True)
                observation = request_orchestrator.analyse_screen(
                    image_bytes, package_name=package_name, captured_at=captured_at,
                    screen_width=width, screen_height=height,
                )
                self.send_json(200, {"success": True, "observation": {
                    "package_name": observation.package_name,
                    "captured_at": observation.captured_at,
                    "screen_width": observation.screen_width,
                    "screen_height": observation.screen_height,
                    "screen_state": observation.screen_state,
                    "elements": [{
                        "element_id": item.element_id, "label": item.label,
                        "bounds": list(item.bounds), "confidence": item.confidence,
                        "control_type": item.control_type,
                    } for item in observation.elements],
                }})
            except (ValueError, binascii.Error) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(503, {"success": False, "error": "Local screen vision is unavailable or failed"})
            return

        if self.path in ("/connectors/connect", "/connectors/disconnect"):
            app_id = payload.get("app_id")
            if not isinstance(app_id, str) or not app_id.strip():
                self.send_json(400, {"success": False, "error": "A valid app_id is required"})
                return
            result = (
                request_orchestrator.connect_app(app_id)
                if self.path == "/connectors/connect"
                else request_orchestrator.disconnect_app(app_id)
            )
            self.send_json(200 if result.get("ok") else 409, {"success": bool(result.get("ok")), **result})
            return

        if self.path == "/connectors/approve":
            if payload.get("owner_confirmed") is not True:
                self.send_json(403, {"success": False, "error": "Explicit owner confirmation is required"})
                return
            app_id = payload.get("app_id")
            capability_id = payload.get("capability_id")
            arguments = payload.get("arguments", {})
            if not isinstance(app_id, str) or not isinstance(capability_id, str) or not isinstance(arguments, dict):
                self.send_json(400, {"success": False, "error": "Valid app, capability and arguments are required"})
                return
            canonical_id = "app." + app_id.strip().lower() + "." + capability_id.strip().lower()
            try:
                approval = get_central_authorization().request_approval(
                    token, canonical_id, arguments, owner_confirmed=True,
                )
            except CapabilityAuthorizationError as exc:
                self.send_json(403, {"success": False, "error": str(exc)})
                return
            except (AuthorizationError, ValueError) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
                return
            self.send_json(200, {
                **approval, "app_id": app_id, "capability_id": capability_id,
            })
            return

        if self.path == "/connectors/execute":
            app_id = payload.get("app_id")
            capability_id = payload.get("capability_id")
            arguments = payload.get("arguments", {})
            receipt = payload.get("approval_token")
            if not isinstance(app_id, str) or not isinstance(capability_id, str) or not isinstance(arguments, dict):
                self.send_json(400, {"success": False, "error": "Valid app, capability and arguments are required"})
                return
            canonical_id = "app." + app_id.strip().lower() + "." + capability_id.strip().lower()
            try:
                outcome = get_execution_engine().execute(
                    token, canonical_id, arguments,
                    target="app_connector", approval_token=receipt,
                )
            except ValueError as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
                return
            result = outcome.to_dict()
            # An attempted but unverified connector action is not reported as success.
            success = outcome.status == "completed"
            status_code = 200 if outcome.status in {"completed", "unverified"} else (
                403 if outcome.status == "authorization_denied" else 409
            )
            self.send_json(status_code, {
                "success": success,
                "status": outcome.status,
                "message": outcome.message,
                "app_id": app_id,
                "capability_id": capability_id,
                "verification": result["data"].get("verification", "not_performed"),
                "execution": result,
            })
            return

        if self.path == "/execution/feedback":
            task_id = payload.get("task_id")
            outcome = payload.get("outcome")
            feedback_states = {
                "opened": ("handoff_opened", "unverified"),
                "submitted": ("submitted_unverified", "unverified"),
                "cancelled": ("cancelled", "not_performed"),
                "failed": ("failed", "not_performed"),
                "uncertain": ("uncertain", "unverified"),
            }
            if not isinstance(task_id, str) or not task_id or len(task_id) > 200 or not isinstance(outcome, str) or outcome not in feedback_states:
                self.send_json(400, {"success": False, "error": "A valid task_id and supported outcome are required"})
                return
            try:
                status, verification = feedback_states[outcome]
                event = _execution_journal.record(
                    owner_auth.verify_session(token)["id"], task_id, status,
                    verification=verification,
                )
                self.send_json(200, {
                    "success": True, "event": event,
                    "message": (
                        "Android reported that the handoff was submitted; delivery is not verified."
                        if outcome == "submitted" else
                        "Android feedback recorded. Opening an app is not proof that the requested task completed."
                        if outcome == "opened" else
                        "Android feedback recorded."
                    ),
                })
            except ValueError:
                self.send_json(409, {"success": False, "error": "Feedback does not match an active handoff or task state"})
            except Exception:
                self.send_json(500, {"success": False, "error": "Execution feedback could not be recorded"})
            return

        if self.path == "/chat/approve":
            approval_started = time.perf_counter()
            plan_id = payload.get("plan_id")
            if payload.get("owner_confirmed") is not True or not isinstance(plan_id, str):
                self.send_json(403, {"success": False, "error": "Explicit owner confirmation is required"})
                return
            owner = owner_auth.verify_session(token)
            owner_id = owner["id"]
            with _pending_chat_plans_lock:
                stored = _pending_chat_plans.get(owner_id)
                if not stored or stored.get("plan_id") != plan_id:
                    self.send_json(409, {"success": False, "error": "This action plan is no longer pending"})
                    return
                if stored["expires_at"] <= time.time():
                    expired_plan = _pending_chat_plans.pop(owner_id)
                    _cancel_plan_journal(owner_id, expired_plan)
                    self.send_json(409, {"success": False, "error": "This action plan expired or is no longer pending"})
                    return
                pending_plan = _pending_chat_plans.pop(owner_id)
            try:
                service = get_action_service()
                steps = _validate_chat_plan(service, pending_plan["steps"])
                results = []
                for index, step in enumerate(steps):
                    task_id = f"{plan_id}:{index}"
                    action_label = step.get("action") or step.get("tool_id") or "unknown_tool"
                    _execution_journal.record(owner_id, task_id, "approved", action=action_label)
                    _execution_journal.record(owner_id, task_id, "started", action=action_label)
                    try:
                        if step.get("source") == "toolbox":
                            result = _execute_toolbox_request(
                                token, step["tool_id"], step["arguments"],
                            )
                        else:
                            approval = _request_builtin_approval(
                                token, step["action"], step["arguments"],
                            )
                            result = _execute_builtin_action_request(
                                token, step["action"], step["arguments"],
                                approval["approval_token"],
                            )
                        if not isinstance(result, dict):
                            result = {"status": "execution_failed", "message": "Action returned an invalid result"}
                    except AuthorizationError:
                        result = {"status": "authorization_failed", "message": "Owner authorization expired during the plan"}
                    except Exception:
                        result = {"status": "execution_failed", "message": "This step failed safely"}
                    if result.get("status") in {"executed_unverified", "handoff_required"}:
                        if step.get("action") in MOBILE_ACTION_URLS:
                            result["launch_url"] = MOBILE_ACTION_URLS[step["action"]]
                        if step.get("action") == "send_sms":
                            result["sms_payload"] = step["arguments"]
                    result["task_id"] = task_id
                    results.append(result)
                    status = result.get("status")
                    if status == "handoff_required":
                        journal_status, verification = "handoff", "unverified"
                    elif status == "executed_unverified":
                        journal_status, verification = "uncertain", "unverified"
                    elif status in {"completed", "verified"}:
                        journal_status, verification = "verified", "verified"
                    else:
                        journal_status, verification = "failed", "not_performed"
                    _execution_journal.record(
                        owner_id, task_id, journal_status,
                        action=action_label, verification=verification,
                    )
                    # A handoff requires the user/device to complete a separate
                    # step; do not continue a multi-step plan past that boundary.
                    if step.get("source") == "toolbox" and result.get("status") == "completed":
                        continue
                    if result.get("status") not in {"executed_unverified", "handoff_required"}:
                        break
                    if result.get("status") == "handoff_required":
                        break
                attempted = sum(
                    1 for item in results
                    if item.get("status") in {"executed_unverified", "handoff_required"}
                )
                unverified = sum(
                    1 for item in results if item.get("status") == "executed_unverified"
                )
                handoffs = sum(
                    1 for item in results if item.get("status") == "handoff_required"
                )
                toolbox_only = bool(steps) and all(step.get("source") == "toolbox" for step in steps)
                toolbox_completed = sum(1 for item in results if item.get("status") == "completed")
                all_toolbox_completed = toolbox_only and len(results) == len(steps) and toolbox_completed == len(steps)
                response = {
                    # Android actions are not considered completed by the
                    # backend merely because a command or handoff was issued.
                    "success": all_toolbox_completed,
                    "status": "completed" if all_toolbox_completed else (
                        "handoff_required" if handoffs else (
                            "unverified" if unverified else "failed"
                        )
                    ),
                    "action_results": results,
                    "completed_steps": toolbox_completed if toolbox_only else 0,
                    "attempted_steps": attempted,
                    "unverified_steps": unverified,
                    "handoff_steps": handoffs,
                    "total_steps": len(steps),
                }
                if all_toolbox_completed:
                    interpreted = []
                    for step, result in zip(steps, results):
                        policy = step.get("response_policy")
                        item = interpret_tool_result(
                            tool_id=step["tool_id"],
                            status=result.get("status", "failed"),
                            data=result.get("data", {}),
                            message=result.get("message", ""),
                            response_policy=policy,
                        )
                        interpreted.append({
                            "tool_id": step["tool_id"],
                            "data": result.get("data", {}),
                            "response_mode": item["mode"],
                            "reply": item["reply"],
                            "show_result": item["show_result"],
                            "show_technical_details": item["show_technical_details"],
                        })
                    visible_replies = [item["reply"] for item in interpreted if item["reply"]]
                    response["reply"] = "\n".join(visible_replies) or "Done."
                    response["tool_results"] = interpreted
                elif len(results) == 1 and results[0].get("sms_payload"):
                    response["sms_payload"] = results[0]["sms_payload"]
                    response["reply"] = "The SMS details are ready for review in Android's SMS composer. Press Send yourself to send it."
                elif handoffs:
                    response["reply"] = "Neha prepared a device handoff. The mobile app must complete it; no action is being reported as finished yet."
                elif unverified == len(steps):
                    response["reply"] = "The actions were attempted, but Android could not independently verify their results."
                else:
                    response["reply"] = "The plan stopped after a step failed. Earlier attempted steps may not be reversible."
                response["launch_urls"] = [item["launch_url"] for item in results if item.get("launch_url")]
                response["timings_ms"] = {
                    "execution_total": round((time.perf_counter() - approval_started) * 1000, 2),
                }
                self.send_json(200, response)
            except AuthorizationError:
                self.send_json(401, {"success": False, "error": "Login required"})
            except (ActionServiceConfigurationError, OwnerAccountError):
                self.send_json(503, {"success": False, "error": "Neha action service is not configured"})
            except ValueError as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(500, {"success": False, "error": "Approved action plan failed safely"})
            return

        if self.path == "/chat/cancel":
            plan_id = payload.get("plan_id")
            owner = owner_auth.verify_session(token)
            owner_id = owner["id"]
            if not isinstance(plan_id, str) or not plan_id:
                self.send_json(400, {"success": False, "cancelled": False, "error": "A valid plan ID is required"})
                return
            with _pending_chat_plans_lock:
                stored = _pending_chat_plans.get(owner_id)
                if not stored or stored.get("plan_id") != plan_id:
                    self.send_json(409, {"success": False, "cancelled": False, "error": "This action plan is no longer pending"})
                    return
                cancelled_plan = _pending_chat_plans.pop(owner_id, None)
            _cancel_plan_journal(owner_id, cancelled_plan)
            self.send_json(200, {"success": True, "cancelled": True})
            return

        if self.path == "/chat/compact":
            messages = payload.get("messages")
            if not isinstance(messages, list) or not 1 <= len(messages) <= 25:
                self.send_json(400, {"success": False, "error": "A batch of 1–25 messages is required"})
                return
            owner = owner_auth.verify_session(token)
            memory_owner = NEHA_CLOUD_OWNER_ID
            if not memory_owner or owner.get("id") != owner_auth.owner_id:
                self.send_json(503, {"success": False, "error": "Persistent memory is not configured"})
                return
            result = gateway.extract_and_save_memories(messages, memory_owner)
            if not result.get("success"):
                self.send_json(503, {"success": False, "error": "Memory extraction or saving failed; chat was preserved"})
                return
            if not chat_history.save_history([]):
                self.send_json(500, {"success": False, "error": "Memories saved, but chat history could not be cleared"})
                return
            self.send_json(200, {"success": True, "saved": result.get("saved", 0), "cleared": True})
            return

        if self.path == "/chat/history":
            history = payload.get("history")
            if not isinstance(history, list) or len(history) > 40:
                self.send_json(400, {"success": False, "error": "History must be a list of at most 40 messages"})
                return
            safe_history = []
            for item in history:
                if (isinstance(item, dict) and item.get("role") in ("user", "assistant")
                        and isinstance(item.get("content"), str) and item["content"].strip()
                        and len(item["content"]) <= 4000):
                    safe_history.append({"role": item["role"], "content": item["content"]})
            if not chat_history.save_history(safe_history):
                self.send_json(500, {"success": False, "error": "Chat history could not be saved"})
                return
            self.send_json(200, {"success": True})
            return

        if self.path == "/memory/save":
            memory, category = payload.get("memory"), payload.get("category", "general")
            if not isinstance(memory, str) or not memory.strip() or len(memory) > 5000:
                self.send_json(400, {"success": False, "error": "Memory must contain 1–5000 characters"})
                return
            if not isinstance(category, str) or len(category) > 100:
                self.send_json(400, {"success": False, "error": "Invalid category"})
                return
            if not NEHA_CLOUD_OWNER_ID or not save_cloud_memory(NEHA_CLOUD_OWNER_ID, memory, category):
                self.send_json(503, {"success": False, "error": "Neha cloud memory is not configured or save failed"})
                return
            self.send_json(200, {"success": True})
            return

        if self.path == "/memory/load":
            if not NEHA_CLOUD_OWNER_ID:
                self.send_json(503, {"success": False, "error": "Neha cloud memory is not configured"})
                return
            memories = load_cloud_memories(NEHA_CLOUD_OWNER_ID)
            if memories is None:
                self.send_json(503, {"success": False, "error": "Neha cloud memory could not be loaded"})
                return
            self.send_json(200, {"success": True, "memories": memories})
            return

        if self.path in ("/actions/approve", "/actions/execute"):
            try:
                service = get_action_service()
                action, arguments = payload.get("action"), payload.get("arguments", {})
                if self.path == "/actions/approve":
                    if payload.get("owner_confirmed") is not True:
                        self.send_json(403, {"success": False, "error": "Explicit confirmation is required"})
                        return
                    self.send_json(200, _request_builtin_approval(token, action, arguments))
                    return
                result = _execute_builtin_action_request(
                    token, action, arguments, payload.get("approval_token"),
                )
                self.send_json(200, result)
            except AuthorizationError:
                self.send_json(401, {"success": False, "error": "Login required"})
            except ActionServiceConfigurationError:
                self.send_json(503, {"success": False, "error": "Neha action service is not configured"})
            except ValueError as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(500, {"success": False, "error": "Action request failed safely"})
            return

        message = payload.get("message", "")
        if not isinstance(message, str) or not message.strip():
            self.send_json(400, {"error": "Message is required"})
            return
        if len(message) > 10_000:
            self.send_json(400, {"error": "Message is too long"})
            return
        history = payload.get("history", [])
        if not isinstance(history, list) or len(history) > 40:
            self.send_json(400, {"error": "Conversation history must be a list of at most 40 messages"})
            return
        safe_history = []
        for item in history:
            if (
                isinstance(item, dict)
                and item.get("role") in ("user", "assistant")
                and isinstance(item.get("content"), str)
                and item["content"].strip()
                and len(item["content"]) <= 10_000
            ):
                safe_history.append({"role": item["role"], "content": item["content"]})
        owner = owner_auth.verify_session(token)
        owner_id = owner["id"]

        try:
            with _pending_chat_plans_lock:
                # A fresh request invalidates any older, unconfirmed plan.
                _pending_chat_plans.pop(owner_id, None)

            planning_started = time.perf_counter()
            routed = request_orchestrator.handle(
                message.strip(),
                history=safe_history,
                user_id=NEHA_CLOUD_OWNER_ID or None,
            )
            planning_ms = round((time.perf_counter() - planning_started) * 1000, 2)
            route = routed.get("route")
            response_data = {
                "reply": str(routed.get("reply", "")), "route": route,
                "timings_ms": {"planning": planning_ms},
            }
            # Structured research metadata is additive; legacy chat fields remain.
            if route == "research" and isinstance(routed.get("research"), dict):
                response_data["research"] = routed["research"]

            if route == "action_plan":
                service = get_action_service()
                available = {
                    item.get("name"): item
                    for item in service.list_actions(token)
                    if isinstance(item, dict) and item.get("enabled") is True
                }
                validated = _validate_chat_plan(service, routed.get("steps", []))
                if any(
                    step.get("source") != "toolbox" and step.get("action") not in available
                    for step in validated
                ):
                    self.send_json(400, {"reply": "That action is not currently enabled.", "route": "planning_error"})
                    return
                plan_id = secrets.token_urlsafe(24)
                # Establish every task in the journal before making the plan
                # visible as pending. Approval can then only advance a task
                # from the required initial "planned" state.
                for index, step in enumerate(validated):
                    _execution_journal.record(
                        owner_id, f"{plan_id}:{index}", "planned",
                        action=step.get("action") or step.get("tool_id") or "unknown_tool",
                    )
                with _pending_chat_plans_lock:
                    _pending_chat_plans[owner_id] = {
                        "plan_id": plan_id,
                        "steps": validated,
                        "expires_at": time.time() + _PENDING_CHAT_PLAN_TTL_SECONDS,
                    }
                response_data["pending_plan"] = {
                    "plan_id": plan_id,
                    "expires_in_seconds": _PENDING_CHAT_PLAN_TTL_SECONDS,
                    "steps": [
                        {
                            "action": step.get("action") or step.get("tool_id"),
                            "tool_id": step.get("tool_id"),
                            "arguments": step["arguments"],
                        }
                        for step in validated
                    ],
                }
            self.send_json(200, response_data)
        except AuthorizationError:
            self.send_json(401, {"success": False, "error": "Login required"})
        except (ActionServiceConfigurationError, OwnerAccountError):
            self.send_json(503, {"reply": "Neha's action service is not configured yet."})
        except ValueError as exc:
            self.send_json(400, {"reply": str(exc), "route": "planning_error"})
        except Exception:
            self.send_json(500, {"error": "Neha could not process that message"})

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), NehaAPIHandler)
    print(f"Neha API listening on http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nNeha API stopped.")
    finally:
        server.server_close()
