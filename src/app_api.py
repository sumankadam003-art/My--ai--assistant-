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
    from .cloud_memory import (
        NEHA_CLOUD_OWNER_ID, save_cloud_memory, load_cloud_memories,
    )
    from .action_registry import build_default_action_manager, MOBILE_ACTION_URLS
    from .action_service_factory import build_authorized_action_service, ActionServiceConfigurationError
    from .authorized_action_service import AuthorizationError
    from .action_authorization import ApprovalStore
    from .control_plane.authorization import CentralAuthorizationService, CapabilityAuthorizationError
    from .control_plane.execution import CentralExecutionEngine
    from .local_owner_auth import LocalOwnerAuth, OwnerAccountError
    from .app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime
except ImportError:
    from neha_gateway import NehaGateway
    from request_orchestrator import RequestOrchestrator
    from cloud_memory import (
        NEHA_CLOUD_OWNER_ID, save_cloud_memory, load_cloud_memories,
    )
    from action_registry import build_default_action_manager, MOBILE_ACTION_URLS
    from action_service_factory import build_authorized_action_service, ActionServiceConfigurationError
    from authorized_action_service import AuthorizationError
    from action_authorization import ApprovalStore
    from control_plane.authorization import CentralAuthorizationService, CapabilityAuthorizationError
    from control_plane.execution import CentralExecutionEngine
    from local_owner_auth import LocalOwnerAuth, OwnerAccountError
    from app_connectors.runtime import AppConnectorRuntime, ScreenUnderstandingRuntime

# Keep this API on loopback. Do not expose it to a LAN or public interface.
HOST = os.getenv("NEHA_API_HOST", "127.0.0.1")
PORT = 8765
gateway = NehaGateway()
owner_auth = LocalOwnerAuth(session_ttl_seconds=None)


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
_action_service = None
_action_service_lock = threading.Lock()
_pending_chat_plans = {}
_pending_chat_plans_lock = threading.Lock()
_PENDING_CHAT_PLAN_TTL_SECONDS = 120
_central_approvals = ApprovalStore(ttl_seconds=120)
_central_authorization = None
_central_authorization_auth = None
_execution_engine = None
_execution_engine_auth = None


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


def _python_execution_adapter(*, descriptor, arguments, owner_id):
    """Run an existing trusted Termux action after central authorization."""
    action = descriptor.get("legacy_action")
    if not isinstance(action, str) or action == "send_sms":
        return {"status": "unsupported", "message": "This capability is not supported by the Termux Python adapter."}
    service = get_action_service()
    result = service._bridge.execute(
        action, arguments=arguments, actor=owner_id, approved=True,
    )
    if getattr(result, "status", None) == "executed_unverified":
        return {
            "status": "unverified",
            "message": result.message or "The Termux action returned; physical outcome was not independently verified.",
            "data": {"action": action, "request_id": result.request_id},
        }
    return {
        "status": "failed",
        "message": getattr(result, "message", "The Termux action did not complete."),
        "data": {"action": action, "engine_status": getattr(result, "status", "unknown")},
    }


def _android_execution_adapter(*, descriptor, arguments, owner_id):
    """Return a narrowly scoped handoff for actions the mobile app can perform."""
    action = descriptor.get("legacy_action")
    if action in MOBILE_ACTION_URLS:
        return {
            "status": "handoff_required",
            "message": "Review and open the requested app on Android.",
            "data": {"operation": "open_url", "url": MOBILE_ACTION_URLS[action], "action": action},
        }
    if action == "send_sms":
        clean = get_action_service()._validate_arguments(action, arguments)
        return {
            "status": "handoff_required",
            "message": "Review the recipient and message in the Android SMS composer, then press Send yourself.",
            "data": {"operation": "compose_sms", "recipient": clean["recipient"], "message": clean["message"]},
        }
    return {
        "status": "unsupported",
        "message": "This Android capability has no mobile execution adapter yet.",
        "data": {"action": action or ""},
    }


def _connector_execution_adapter(*, descriptor, arguments, owner_id):
    capability_id = descriptor.get("capability_id", "")
    parts = capability_id.split(".", 2)
    if len(parts) != 3 or parts[0] != "app":
        return {"status": "failed", "message": "Connector capability ID is malformed."}
    result = request_orchestrator.execute_app_capability(
        parts[1], parts[2], arguments, actor=owner_id, owner_approved=True,
    )
    if result.get("status") == "completed" and result.get("verification") == "verified":
        status = "completed"
    elif result.get("status") == "unverified":
        status = "unverified"
    else:
        status = "failed"
    return {
        "status": status,
        "message": result.get("message") or "Connector execution returned no message.",
        "data": {"app_id": parts[1], "capability_id": parts[2], "verification": result.get("verification")},
    }


def get_execution_engine():
    global _execution_engine, _execution_engine_auth
    if _execution_engine is None or _execution_engine_auth is not owner_auth:
        _execution_engine = CentralExecutionEngine(
            authorization_service=get_central_authorization(),
            adapters={
                "python": _python_execution_adapter,
                "android": _android_execution_adapter,
                "app_connector": _connector_execution_adapter,
            },
        )
        _execution_engine_auth = owner_auth
    return _execution_engine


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
    """Validate every proposed step before any step is executed."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
        raise ValueError("The proposed action plan is invalid.")
    validated = []
    for step in steps:
        if not isinstance(step, dict):
            raise ValueError("The proposed action plan is invalid.")
        action = step.get("legacy_action", step.get("action"))
        arguments = step.get("arguments", {})
        service._find_action(action)
        clean_arguments = service._validate_arguments(action, arguments)
        validated.append({"action": action, "arguments": clean_arguments})
    if len(validated) > 1 and any(item["action"] == "send_sms" for item in validated):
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
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "http://localhost:8081")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()
        self.wfile.write(body)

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
        if self.path == "/health":
            self.send_json(200, {
                "ok": True,
                "service": "Neha API",
                "cloud_memory_configured": bool(NEHA_CLOUD_OWNER_ID),
            })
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
            "/chat", "/chat/approve", "/chat/cancel", "/memory/save", "/memory/load",
            "/actions/approve", "/actions/execute",
            "/connectors/connect", "/connectors/disconnect",
            "/connectors/approve", "/connectors/execute", "/screen/analyse",
            "/execution/approve", "/execution/execute",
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

        if self.path == "/execution/approve":
            capability_id = payload.get("capability_id")
            arguments = payload.get("arguments", {})
            if not isinstance(capability_id, str) or not isinstance(arguments, dict):
                self.send_json(400, {"success": False, "error": "A capability ID and argument object are required"})
                return
            try:
                approval = get_central_authorization().request_approval(
                    token, capability_id, arguments,
                    owner_confirmed=payload.get("owner_confirmed") is True,
                )
                self.send_json(200, approval)
            except CapabilityAuthorizationError as exc:
                self.send_json(403, {"success": False, "error": str(exc)})
            except (AuthorizationError, ValueError) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            return

        if self.path == "/execution/execute":
            capability_id = payload.get("capability_id")
            arguments = payload.get("arguments", {})
            target = payload.get("target")
            if not isinstance(capability_id, str) or not isinstance(arguments, dict) or not isinstance(target, str):
                self.send_json(400, {"success": False, "error": "Capability ID, target and argument object are required"})
                return
            try:
                outcome = get_execution_engine().execute(
                    token, capability_id, arguments,
                    target=target, approval_token=payload.get("approval_token"),
                )
                data = outcome.to_dict()
                success = outcome.status in {"completed", "handoff_required", "unverified"}
                status_code = 200 if success else (403 if outcome.status == "authorization_denied" else 409)
                self.send_json(status_code, {"success": success, "execution": data})
            except ValueError as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
            except Exception:
                self.send_json(500, {"success": False, "error": "Execution request failed safely"})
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
                authorization = get_central_authorization().authorize_execution(
                    token, canonical_id, arguments, receipt,
                )
            except CapabilityAuthorizationError as exc:
                self.send_json(403, {"success": False, "error": str(exc)})
                return
            except (AuthorizationError, ValueError) as exc:
                self.send_json(400, {"success": False, "error": str(exc)})
                return
            capability = authorization["descriptor"]
            result = request_orchestrator.execute_app_capability(
                app_id, capability_id, arguments,
                actor=authorization["owner_id"],
                owner_approved=capability.get("requires_approval") is True,
            )
            self.send_json(200 if result.get("ok") else 409, {"success": bool(result.get("ok")), **result})
            return

        if self.path == "/chat/approve":
            plan_id = payload.get("plan_id")
            if payload.get("owner_confirmed") is not True or not isinstance(plan_id, str):
                self.send_json(403, {"success": False, "error": "Explicit owner confirmation is required"})
                return
            owner = owner_auth.verify_session(token)
            owner_id = owner["id"]
            with _pending_chat_plans_lock:
                stored = _pending_chat_plans.get(owner_id)
                if not stored or stored.get("plan_id") != plan_id or stored["expires_at"] <= time.monotonic():
                    _pending_chat_plans.pop(owner_id, None)
                    self.send_json(409, {"success": False, "error": "This action plan expired or is no longer pending"})
                    return
                pending_plan = _pending_chat_plans.pop(owner_id)
            try:
                service = get_action_service()
                steps = _validate_chat_plan(service, pending_plan["steps"])
                results = []
                for step in steps:
                    try:
                        get_central_authorization().authorize_request(
                            token, _builtin_capability_id(step["action"])
                        )
                        approval = service.request_approval(token, step["action"], step["arguments"])
                        result = service.execute(token, step["action"], step["arguments"], approval["approval_token"])
                        if not isinstance(result, dict):
                            result = {"status": "execution_failed", "message": "Action returned an invalid result"}
                    except AuthorizationError:
                        result = {"status": "authorization_failed", "message": "Owner authorization expired during the plan"}
                    except Exception:
                        result = {"status": "execution_failed", "message": "This step failed safely"}
                    if result.get("status") == "executed_unverified":
                        if step["action"] in MOBILE_ACTION_URLS:
                            result["launch_url"] = MOBILE_ACTION_URLS[step["action"]]
                        if step["action"] == "send_sms":
                            result["sms_payload"] = step["arguments"]
                    results.append(result)
                    if result.get("status") != "executed_unverified":
                        break
                completed = sum(1 for item in results if item.get("status") == "executed_unverified")
                response = {
                    "success": completed == len(steps),
                    "action_results": results,
                    "completed_steps": completed,
                    "total_steps": len(steps),
                }
                if len(results) == 1 and results[0].get("sms_payload"):
                    response["sms_payload"] = results[0]["sms_payload"]
                    response["reply"] = "The SMS details are ready. Review them in Android's SMS composer and press Send yourself."
                elif completed == len(steps):
                    response["reply"] = "The approved action plan finished. Android could not independently verify every physical result."
                else:
                    response["reply"] = "The plan stopped after a step failed. Earlier completed steps may not be reversible."
                response["launch_urls"] = [item["launch_url"] for item in results if item.get("launch_url")]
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
                _pending_chat_plans.pop(owner_id, None)
            self.send_json(200, {"success": True, "cancelled": True})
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
                    get_central_authorization().authorize_request(
                        token, _builtin_capability_id(action)
                    )
                    self.send_json(200, service.request_approval(token, action, arguments))
                    return
                sms_payload = (
                    service._validate_arguments("send_sms", arguments)
                    if action == "send_sms" else None
                )
                get_central_authorization().authorize_request(
                    token, _builtin_capability_id(action)
                )
                result = service.execute(token, action, arguments, payload.get("approval_token"))
                if (
                    isinstance(result, dict)
                    and result.get("status") == "executed_unverified"
                    and result.get("action") in MOBILE_ACTION_URLS
                ):
                    result["launch_url"] = MOBILE_ACTION_URLS[result["action"]]
                if (
                    isinstance(result, dict)
                    and result.get("status") == "executed_unverified"
                    and result.get("action") == "send_sms"
                    and sms_payload is not None
                ):
                    result["sms_payload"] = sms_payload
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

            routed = request_orchestrator.handle(
                message.strip(),
                history=safe_history,
                user_id=NEHA_CLOUD_OWNER_ID or None,
            )
            route = routed.get("route")
            response_data = {"reply": str(routed.get("reply", "")), "route": route}

            if route == "action_plan":
                service = get_action_service()
                available = {
                    item.get("name"): item
                    for item in service.list_actions(token)
                    if isinstance(item, dict) and item.get("enabled") is True
                }
                validated = _validate_chat_plan(service, routed.get("steps", []))
                if any(step["action"] not in available for step in validated):
                    self.send_json(400, {"reply": "That action is not currently enabled.", "route": "planning_error"})
                    return
                plan_id = secrets.token_urlsafe(24)
                with _pending_chat_plans_lock:
                    _pending_chat_plans[owner_id] = {
                        "plan_id": plan_id,
                        "steps": validated,
                        "expires_at": time.monotonic() + _PENDING_CHAT_PLAN_TTL_SECONDS,
                    }
                response_data["pending_plan"] = {
                    "plan_id": plan_id,
                    "expires_in_seconds": _PENDING_CHAT_PLAN_TTL_SECONDS,
                    "steps": [
                        {"action": step["action"], "arguments": step["arguments"]}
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
