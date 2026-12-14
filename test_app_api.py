import json
import threading
import tempfile
from pathlib import Path
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

import app_api


class FakeCentralAuthorization:
    ACTION_IDS = {
        "safe test": "device.battery",
        "send_sms": "messaging.sms.compose",
        **{action: "app." + action.split()[1] + ".open" for action in app_api.MOBILE_ACTION_URLS},
    }

    class Registry:
        @staticmethod
        def validate_builtin_arguments(capability_id, arguments):
            return True

    def __init__(self):
        self.capability_registry = self.Registry()

    def authorize_request(self, token, capability_id):
        return {"owner_id": "test-owner", "descriptor": {"capability_id": capability_id}}

    def request_approval(self, token, capability_id, arguments, *, owner_confirmed):
        if owner_confirmed is not True:
            raise PermissionError("confirmation required")
        return {"success": True, "approval_token": "single-use-token", "expires_in_seconds": 120}

    def authorize_execution(self, token, capability_id, arguments, approval_token=None):
        action = next((name for name, value in self.ACTION_IDS.items() if value == capability_id), None)
        if token != "valid" or approval_token != "single-use-token" or action is None:
            raise PermissionError("approval denied")
        return {
            "owner_id": "test-owner",
            "descriptor": {
                "capability_id": capability_id,
                "source": "builtin",
                "legacy_action": action,
                "platforms": ["android", "termux"],
            },
        }


class FakeActionService:
    class Bridge:
        def __init__(self, service):
            self.service = service

        def execute(self, action, *, arguments, actor, approved):
            if approved is not True or actor != "test-owner":
                return {"success": False, "status": "permission_denied", "action": action}
            self.service.executed.append(action)
            if action in self.service.fail_actions:
                return {"success": False, "status": "execution_failed", "action": action}
            return {
                "success": True,
                "status": "executed_unverified",
                "action": action,
                "message": "Test action ran",
                "verification": "not_performed",
            }

    def __init__(self):
        self.executed = []
        self.fail_actions = set()
        self._bridge = self.Bridge(self)

    def list_actions(self, identity=None):
        return [
            {"name": "safe test", "description": "A safe test action", "enabled": True},
            {"name": "send_sms", "description": "Prepare SMS", "enabled": True},
        ]

    def _find_action(self, action):
        if action not in ("safe test", "send_sms", *app_api.MOBILE_ACTION_URLS):
            raise ValueError("This action is not registered.")
        return {"name": action, "enabled": True}

    @staticmethod
    def _validate_arguments(action, arguments):
        if action == "safe test" and arguments == {}:
            return {}
        if action in app_api.MOBILE_ACTION_URLS and arguments == {}:
            return {}
        if action == "send_sms" and set(arguments) == {"recipient", "message"}:
            return arguments
        raise ValueError("Invalid arguments.")

    def request_approval(self, identity, action, arguments):
        return {"success": True, "approval_token": "single-use-token"}

    def execute(self, identity, action, arguments, approval_token):
        if approval_token != "single-use-token":
            return {"success": False, "status": "approval_invalid"}
        self.executed.append(action)
        if action in self.fail_actions:
            return {"success": False, "status": "execution_failed", "action": action}
        if action in ("safe test", "send_sms") or action in app_api.MOBILE_ACTION_URLS:
            return {
                "success": True,
                "status": "executed_unverified",
                "action": action,
                "message": "Test action ran",
            }
        return {
            "success": False,
            "status": "action_unavailable",
            "action": action,
        }


class ActionAPIIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.service = FakeActionService()
        app_api._pending_chat_plans.clear()
        class FakeAuth:
            owner_id = "test-owner"
            def verify_session(self, token):
                return {"id": "test-owner"} if token == "valid" else None
            def verify_challenge(self, challenge_id, answer):
                return challenge_id == "test-challenge" and answer == "owner-answer"
            def logout(self, token):
                return token == "valid"
            def create_challenge(self):
                return {"challenge_id": "test-challenge", "challenge": 1234, "expires_in": 120}
        self.auth_patch = patch.object(app_api, "owner_auth", FakeAuth())
        self.auth_patch.start()
        self.addCleanup(self.auth_patch.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app_api.NehaAPIHandler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%s" % self.server.server_address[1]
        self.service_patch = patch.object(app_api, "get_action_service", lambda: self.service)
        self.service_patch.start()
        self.addCleanup(self.service_patch.stop)
        self.central_patch = patch.object(
            app_api, "get_central_authorization",
            lambda: FakeCentralAuthorization(),
        )
        self.central_patch.start()
        self.addCleanup(self.central_patch.stop)
        self.capability_patch = patch.object(
            app_api, "_builtin_capability_id", lambda action: FakeCentralAuthorization.ACTION_IDS[action],
        )
        self.capability_patch.start()
        self.addCleanup(self.capability_patch.stop)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, body=None, token=None):
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        request = Request(self.base + path, data=data,
                          headers=headers, method=method)
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as error:
            response = error
        return response.code, json.loads(response.read().decode())

    def test_send_json_handles_client_disconnect_without_raising(self):
        handler = object.__new__(app_api.NehaAPIHandler)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = Mock()
        handler.wfile.write.side_effect = BrokenPipeError()

        self.assertFalse(handler.send_json(200, {"ok": True}))

    def test_maintenance_workshop_challenge_creates_separate_idle_session(self):
        status, challenge = self.request("POST", "/maintenance/auth/challenge")
        self.assertEqual(status, 200)
        self.assertEqual(challenge["challenge_id"], "test-challenge")
        self.assertEqual(challenge["challenge"], 1234)

        status, rejected = self.request("POST", "/maintenance/auth/verify", {
            "challenge_id": "test-challenge", "answer": "wrong",
        })
        self.assertEqual(status, 401)
        self.assertFalse(rejected["success"])

        status, session = self.request("POST", "/maintenance/auth/verify", {
            "challenge_id": "test-challenge", "answer": "owner-answer",
        })
        self.assertEqual(status, 200)
        self.assertTrue(session["success"])
        self.assertEqual(session["expires_in"], 600)
        token = session["access_token"]
        self.assertIsNone(app_api.owner_auth.verify_session(token))
        self.assertTrue(app_api.maintenance_sessions.verify(token))

        status, checked = self.request("GET", "/maintenance/session", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(checked["success"])

        status, closed = self.request("POST", "/maintenance/auth/logout", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(closed["success"])
        self.assertIsNone(app_api.maintenance_sessions.verify(token))

    def test_health_reports_liveness_and_chat_readiness(self):
        status, result = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertTrue(result["ready"])
        self.assertEqual(result["status"], "ready")
        self.assertTrue(result["checks"]["gateway_initialized"])
        self.assertTrue(result["checks"]["chat_orchestrator_initialized"])

    def test_health_distinguishes_live_server_from_unready_chat_router(self):
        with patch.object(app_api, "request_orchestrator", None):
            status, result = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertFalse(result["ready"])
        self.assertEqual(result["status"], "not_ready")
        self.assertFalse(result["checks"]["chat_orchestrator_initialized"])

    def test_capability_catalogue_requires_login(self):
        status, result = self.request("GET", "/capabilities")
        self.assertEqual(status, 401)
        self.assertFalse(result["success"])

    def test_capability_catalogue_returns_registered_metadata_without_handlers(self):
        catalogue = [
            {"capability_id": "device.battery", "source": "builtin", "description": "Read battery"},
            {"capability_id": "app.demo.read", "source": "app_connector", "description": "Read demo data"},
        ]
        with patch.object(app_api.request_orchestrator, "list_capabilities", return_value=catalogue):
            status, result = self.request("GET", "/capabilities", token="valid")
        self.assertEqual(status, 200)
        self.assertTrue(result["success"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["sources"], {"builtin": 1, "app_connector": 1})
        self.assertEqual(result["capabilities"], catalogue)
        self.assertTrue(all("handler" not in item for item in result["capabilities"]))

    def test_actions_list_requires_login(self):
        status, _ = self.request("GET", "/actions")
        self.assertEqual(status, 401)
        status, result = self.request("GET", "/actions", token="valid")
        self.assertEqual(status, 200)
        self.assertEqual(result["actions"][0]["name"], "safe test")

    def test_action_requires_explicit_confirmation(self):
        status, _ = self.request("POST", "/actions/approve", {"action": "safe test"}, token="valid")
        self.assertEqual(status, 403)
        self.assertEqual(self.service.executed, [])

    def test_confirmed_action_executes_with_single_use_approval(self):
        status, approval = self.request("POST", "/actions/approve", {
            "action": "safe test", "arguments": {}, "owner_confirmed": True
        }, token="valid")
        self.assertEqual(status, 200)
        status, result = self.request("POST", "/actions/execute", {
            "action": "safe test", "arguments": {},
            "approval_token": approval["approval_token"]
        }, token="valid")
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "executed_unverified")
        self.assertFalse(result["success"])
        self.assertEqual(self.service.executed, ["safe test"])

    def execute_with_approval(self, action):
        status, approval = self.request("POST", "/actions/approve", {
            "action": action, "arguments": {}, "owner_confirmed": True
        }, token="valid")
        self.assertEqual(status, 200)
        return self.request("POST", "/actions/execute", {
            "action": action, "arguments": {},
            "approval_token": approval["approval_token"]
        }, token="valid")

    def test_approved_url_actions_return_fixed_launch_urls(self):
        for action, expected_url in app_api.MOBILE_ACTION_URLS.items():
            with self.subTest(action=action):
                status, result = self.execute_with_approval(action)
                self.assertEqual(status, 200)
                self.assertEqual(result["status"], "executed_unverified")
                self.assertEqual(result["launch_url"], expected_url)

    def test_ordinary_action_does_not_return_launch_url(self):
        status, result = self.execute_with_approval("safe test")
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "executed_unverified")
        self.assertNotIn("launch_url", result)

    def test_failed_url_action_does_not_return_launch_url(self):
        self.service.fail_actions.add("open youtube")
        status, result = self.execute_with_approval("open youtube")
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "execution_failed")
        self.assertNotIn("launch_url", result)

    def test_unregistered_action_cannot_receive_an_approval(self):
        status, result = self.request("POST", "/actions/approve", {
            "action": "open nonexistent", "arguments": {}, "owner_confirmed": True,
        }, token="valid")
        self.assertEqual(status, 400)
        self.assertFalse(result["success"])
        self.assertEqual(self.service.executed, [])

    def test_chat_action_plan_requires_owner_confirmation_then_executes(self):
        planned = {
            "route": "action_plan",
            "reply": "I can run the safe test.",
            "steps": [{"legacy_action": "safe test", "arguments": {}}],
        }
        with patch.object(app_api.request_orchestrator, "handle", return_value=planned):
            status, proposal = self.request("POST", "/chat", {"message": "run safe test"}, token="valid")
        self.assertEqual(status, 200)
        self.assertIn("pending_plan", proposal)
        self.assertEqual(self.service.executed, [])

        status, denied = self.request("POST", "/chat/approve", {
            "plan_id": proposal["pending_plan"]["plan_id"], "owner_confirmed": False,
        }, token="valid")
        self.assertEqual(status, 403)
        self.assertEqual(self.service.executed, [])

        status, result = self.request("POST", "/chat/approve", {
            "plan_id": proposal["pending_plan"]["plan_id"], "owner_confirmed": True,
        }, token="valid")
        self.assertEqual(status, 200)
        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "unverified")
        self.assertEqual(result["completed_steps"], 0)
        self.assertEqual(result["attempted_steps"], 1)
        self.assertEqual(result["unverified_steps"], 1)
        self.assertEqual(self.service.executed, ["safe test"])

    def test_chat_plan_can_be_cancelled(self):
        planned = {
            "route": "action_plan", "reply": "Proposed.",
            "steps": [{"legacy_action": "safe test", "arguments": {}}],
        }
        with patch.object(app_api.request_orchestrator, "handle", return_value=planned):
            _, proposal = self.request("POST", "/chat", {"message": "run it"}, token="valid")
        status, result = self.request("POST", "/chat/cancel", {
            "plan_id": proposal["pending_plan"]["plan_id"]
        }, token="valid")
        self.assertEqual(status, 200)
        self.assertTrue(result["cancelled"])
        status, expired = self.request("POST", "/chat/approve", {
            "plan_id": proposal["pending_plan"]["plan_id"], "owner_confirmed": True
        }, token="valid")
        self.assertEqual(status, 409)
        self.assertEqual(self.service.executed, [])

    def test_chat_cancel_rejects_unknown_or_stale_plan_id(self):
        status, result = self.request(
            "POST", "/chat/cancel", {"plan_id": "not-the-pending-plan"}, token="valid"
        )
        self.assertEqual(status, 409)
        self.assertFalse(result["cancelled"])

    def test_chat_cancel_requires_a_plan_id(self):
        status, result = self.request("POST", "/chat/cancel", {}, token="valid")
        self.assertEqual(status, 400)
        self.assertFalse(result["cancelled"])

    def test_chat_multi_step_plan_executes_in_order_after_single_owner_approval(self):
        planned = {
            "route": "action_plan", "reply": "Two-step plan.",
            "steps": [
                {"legacy_action": "safe test", "arguments": {}},
                {"legacy_action": "safe test", "arguments": {}},
            ],
        }
        with patch.object(app_api.request_orchestrator, "handle", return_value=planned):
            _, proposal = self.request("POST", "/chat", {"message": "do two things"}, token="valid")
        status, result = self.request("POST", "/chat/approve", {
            "plan_id": proposal["pending_plan"]["plan_id"], "owner_confirmed": True
        }, token="valid")
        self.assertEqual(status, 200)
        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "unverified")
        self.assertEqual(result["completed_steps"], 0)
        self.assertEqual(result["attempted_steps"], 2)
        self.assertEqual(result["unverified_steps"], 2)
        self.assertEqual(self.service.executed, ["safe test", "safe test"])

    def test_chat_sms_plan_returns_review_payload_for_android_composer(self):
        planned = {
            "route": "action_plan", "reply": "I can prepare that SMS.",
            "steps": [{
                "legacy_action": "send_sms",
                "arguments": {"recipient": "+919876543210", "message": "Hello"},
            }],
        }
        with patch.object(app_api.request_orchestrator, "handle", return_value=planned):
            _, proposal = self.request("POST", "/chat", {"message": "text this person"}, token="valid")
        status, result = self.request("POST", "/chat/approve", {
            "plan_id": proposal["pending_plan"]["plan_id"], "owner_confirmed": True,
        }, token="valid")
        self.assertEqual(status, 200)
        self.assertEqual(result["sms_payload"], {
            "recipient": "+919876543210", "message": "Hello",
        })
        self.assertEqual(self.service.executed, ["send_sms"])

    def test_chat_sms_is_not_allowed_inside_multi_step_plan(self):
        planned = {
            "route": "action_plan", "reply": "Mixed plan.",
            "steps": [
                {"legacy_action": "safe test", "arguments": {}},
                {"legacy_action": "send_sms", "arguments": {"recipient": "+919876543210", "message": "Hello"}},
            ],
        }
        with patch.object(app_api.request_orchestrator, "handle", return_value=planned):
            status, result = self.request("POST", "/chat", {"message": "do both"}, token="valid")
        self.assertEqual(status, 400)
        self.assertEqual(self.service.executed, [])

    def test_chat_unsupported_action_returns_honest_message_without_pending_plan(self):
        with patch.object(app_api.request_orchestrator, "handle", return_value={
            "route": "unsupported",
            "reply": "That capability is not available yet.",
            "steps": [],
        }):
            status, result = self.request(
                "POST", "/chat", {"message": "Do an unsupported action"}, token="valid"
            )
        self.assertEqual(status, 200)
        self.assertEqual(result["route"], "unsupported")
        self.assertEqual(result["reply"], "That capability is not available yet.")
        self.assertNotIn("pending_plan", result)
        self.assertEqual(self.service.executed, [])

    def test_chat_clarification_does_not_create_pending_plan(self):
        with patch.object(app_api.request_orchestrator, "handle", return_value={
            "route": "clarification", "reply": "Who is the recipient?", "steps": []
        }):
            status, result = self.request("POST", "/chat", {"message": "send a message"}, token="valid")
        self.assertEqual(status, 200)
        self.assertEqual(result["reply"], "Who is the recipient?")
        self.assertNotIn("pending_plan", result)

    def test_chat_history_is_forwarded_to_orchestrator(self):
        with patch.object(app_api.request_orchestrator, "handle", return_value={
            "route": "conversation", "reply": "Hello", "steps": []
        }) as handle:
            status, result = self.request("POST", "/chat", {
                "message": "hello",
                "history": [{"role": "user", "content": "Earlier message"}],
            }, token="valid")
        self.assertEqual(status, 200)
        self.assertEqual(result["reply"], "Hello")
        self.assertEqual(handle.call_args.kwargs["history"], [
            {"role": "user", "content": "Earlier message"}
        ])
        self.assertEqual(handle.call_args.kwargs["user_id"], app_api.NEHA_CLOUD_OWNER_ID or None)

    def test_chat_research_returns_structured_report_without_changing_legacy_fields(self):
        research = {
            "status": "partial",
            "mode": "deep",
            "summary": "A fixture report summary.",
            "generated_at": "2026-12-11T00:00:00+00:00",
            "sources": [{
                "source_id": "source-1", "title": "Example source",
                "domain": "example.org", "url": "https://example.org/report",
                "retrieval_status": "retrieved",
            }],
            "findings": [{
                "claim_id": "claim-1", "text": "A supported candidate finding.",
                "assessment": "single_source_support",
                "citations": [{
                    "source_id": "source-1", "title": "Example source",
                    "domain": "example.org", "url": "https://example.org/report",
                    "locator": "paragraph 1", "quote": "Supporting passage.",
                }],
            }],
            "limitations": ["Fixture limitation."],
            "unresolved_questions": ["What remains unknown?"],
            "storage": "not_enabled",
        }
        with patch.object(app_api.request_orchestrator, "handle", return_value={
            "route": "research",
            "reply": "Research partial: fixture findings.",
            "research": research,
            "steps": [],
        }) as handle:
            status, result = self.request(
                "POST", "/chat", {"message": "Research: fixture topic"}, token="valid"
            )
        self.assertEqual(status, 200)
        self.assertEqual(result["route"], "research")
        self.assertEqual(result["reply"], "Research partial: fixture findings.")
        self.assertEqual(result["research"], research)
        self.assertEqual(handle.call_args.kwargs["user_id"], app_api.NEHA_CLOUD_OWNER_ID or None)
        self.assertNotIn("pending_plan", result)

    def test_maintenance_inference_requires_workshop_session(self):
        with patch.object(app_api, "test_provider_inference") as inference:
            status, result = self.request("POST", "/maintenance/health/inference", {"provider": "gemini"}, token="invalid")
        self.assertEqual(status, 401)
        inference.assert_not_called()

    def test_maintenance_inference_uses_fixed_provider_test_for_authorized_session(self):
        token = app_api.maintenance_sessions.issue("test-owner")["access_token"]
        expected = {"status": "ONLINE", "detail": "Gemini generated a test response successfully."}
        with patch.object(app_api, "test_provider_inference", return_value=expected) as inference:
            status, result = self.request("POST", "/maintenance/health/inference", {"provider": "gemini"}, token=token)
        self.assertEqual(status, 200)
        self.assertTrue(result["success"])
        self.assertEqual(result["provider"], "gemini")
        inference.assert_called_once_with("gemini")

    def test_maintenance_inference_rejects_unknown_provider(self):
        token = app_api.maintenance_sessions.issue("test-owner")["access_token"]
        with patch.object(app_api, "test_provider_inference") as inference:
            status, result = self.request("POST", "/maintenance/health/inference", {"provider": "openai"}, token=token)
        self.assertEqual(status, 400)
        inference.assert_not_called()

    def test_maintenance_diagnostics_requires_workshop_session(self):
        with patch.object(app_api, "run_diagnostics") as run:
            status, result = self.request("POST", "/maintenance/diagnostics/run", token="invalid")
        self.assertEqual(status, 401)
        run.assert_not_called()

    def test_maintenance_diagnostics_returns_read_only_report_for_authorized_session(self):
        token = app_api.maintenance_sessions.issue("test-owner")["access_token"]
        expected = {
            "success": True, "read_only": True, "inference_performed": False,
            "personal_data_accessed": False, "findings": [],
        }
        with patch.object(app_api, "run_diagnostics", return_value=expected) as run:
            status, result = self.request("POST", "/maintenance/diagnostics/run", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(result, expected)
        run.assert_called_once_with()

    def test_maintenance_health_requires_a_workshop_session(self):
        with patch.object(app_api, "collect_system_health") as collect:
            status, result = self.request("GET", "/maintenance/health", token="invalid")
        self.assertEqual(status, 401)
        self.assertFalse(result["success"])
        collect.assert_not_called()

    def test_maintenance_health_returns_read_only_report_for_workshop_session(self):
        token = app_api.maintenance_sessions.issue("test-owner")["access_token"]
        expected = {"success": True, "read_only": True, "services": {}, "device": {}}
        with patch.object(app_api, "collect_system_health", return_value=expected) as collect:
            status, result = self.request("GET", "/maintenance/health", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(result, expected)
        collect.assert_called_once_with()

    def test_challenge_login_routes_are_available(self):
        status, challenge = self.request("POST", "/auth/challenge", {})
        self.assertEqual(status, 200)
        self.assertTrue(challenge["challenge_id"])
        status, _ = self.request("POST", "/auth/logout", {}, token="invalid")
        self.assertEqual(status, 401)



    def test_connector_execute_uses_central_engine_and_returns_verification(self):
        class Outcome:
            status = "unverified"
            message = "Connector action was attempted but not independently verified."
            def to_dict(self):
                return {
                    "status": self.status,
                    "message": self.message,
                    "target": "app_connector",
                    "capability_id": "app.demo.demo.read",
                    "owner_id": "test-owner",
                    "data": {"verification": "not_performed"},
                }

        class FakeExecutionEngine:
            def __init__(self):
                self.calls = []
            def execute(self, *args, **kwargs):
                self.calls.append((args, kwargs))
                return Outcome()

        engine = FakeExecutionEngine()
        with patch.object(app_api, "get_execution_engine", return_value=engine):
            status, result = self.request("POST", "/connectors/execute", {
                "app_id": "demo",
                "capability_id": "demo.read",
                "arguments": {"query": "status"},
                "approval_token": "one-time-receipt",
            }, token="valid")

        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "unverified")
        self.assertFalse(result["success"])
        self.assertEqual(result["verification"], "not_performed")
        self.assertEqual(len(engine.calls), 1)
        args, kwargs = engine.calls[0]
        self.assertEqual(args, ("valid", "app.demo.demo.read", {"query": "status"}))
        self.assertEqual(kwargs, {
            "target": "app_connector",
            "approval_token": "one-time-receipt",
        })

    def test_connector_execute_rejects_malformed_arguments_before_engine(self):
        engine = Mock()
        with patch.object(app_api, "get_execution_engine", return_value=engine):
            status, result = self.request("POST", "/connectors/execute", {
                "app_id": "demo",
                "capability_id": "demo.read",
                "arguments": ["not", "an", "object"],
            }, token="valid")
        self.assertEqual(status, 400)
        engine.execute.assert_not_called()

    def test_connector_execute_reports_central_authorization_denial(self):
        class DeniedOutcome:
            status = "authorization_denied"
            message = "Owner authorization or approval failed."
            def to_dict(self):
                return {
                    "status": self.status,
                    "message": self.message,
                    "target": "app_connector",
                    "capability_id": "app.demo.demo.change",
                    "owner_id": "unknown",
                    "data": {"verification": "not_performed"},
                }

        engine = Mock()
        engine.execute.return_value = DeniedOutcome()
        with patch.object(app_api, "get_execution_engine", return_value=engine):
            status, result = self.request("POST", "/connectors/execute", {
                "app_id": "demo",
                "capability_id": "demo.change",
                "arguments": {"enabled": True},
                "approval_token": "invalid-receipt",
            }, token="valid")
        self.assertEqual(status, 403)
        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "authorization_denied")


    def test_get_execution_engine_is_cached_for_current_owner_auth(self):
        old_engine = app_api._central_execution_engine
        old_auth = app_api._central_execution_engine_auth
        self.addCleanup(setattr, app_api, "_central_execution_engine", old_engine)
        self.addCleanup(setattr, app_api, "_central_execution_engine_auth", old_auth)
        app_api._central_execution_engine = None
        app_api._central_execution_engine_auth = None
        central_auth = object()
        engine = object()
        with (
            patch.object(app_api, "get_central_authorization", return_value=central_auth),
            patch.object(app_api, "CentralExecutionEngine", return_value=engine) as factory,
        ):
            self.assertIs(app_api.get_execution_engine(), engine)
            self.assertIs(app_api.get_execution_engine(), engine)
        factory.assert_called_once_with(
            authorization_service=central_auth,
            adapters={
                "app_connector": app_api._execute_app_connector,
                "android": app_api._execute_builtin_action,
                "python": app_api._execute_python,
            },
        )

    def test_connector_adapter_routes_to_registered_runtime_and_preserves_verification(self):
        with patch.object(
            app_api.request_orchestrator,
            "execute_app_capability",
            return_value={
                "status": "completed",
                "message": "Connector operation verified.",
                "verification": "verified",
            },
        ) as execute:
            outcome = app_api._execute_app_connector(
                descriptor={
                    "app_id": "demo",
                    "capability_id": "app.demo.demo.read",
                },
                arguments={"query": "status"},
                owner_id="test-owner",
            )
        self.assertEqual(outcome["status"], "completed")
        self.assertEqual(outcome["data"]["verification"], "verified")
        execute.assert_called_once_with(
            "demo", "demo.read", {"query": "status"},
            actor="test-owner", owner_approved=True,
        )


    def _repair_test_context(self):
        temporary = tempfile.TemporaryDirectory()
        root = Path(temporary.name)
        (root / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
        (root / "tests").mkdir()
        (root / "tests" / "test_sample.py").write_text(
            "from sample import VALUE\n\ndef test_repaired_value():\n    assert VALUE == 2\n",
            encoding="utf-8",
        )

        old_engine = app_api._maintenance_repair_engine
        old_executor = app_api._maintenance_repair_executor
        old_approval = app_api._maintenance_approval_service
        with app_api._maintenance_proposals_lock:
            old_proposals = dict(app_api._maintenance_proposals)
            app_api._maintenance_proposals.clear()

        self.addCleanup(temporary.cleanup)

        def restore_repair_state():
            app_api._maintenance_repair_engine = old_engine
            app_api._maintenance_repair_executor = old_executor
            app_api._maintenance_approval_service = old_approval
            with app_api._maintenance_proposals_lock:
                app_api._maintenance_proposals.clear()
                app_api._maintenance_proposals.update(old_proposals)

        self.addCleanup(restore_repair_state)
        app_api._maintenance_repair_engine = app_api.RepairEngine(root)
        app_api._maintenance_repair_executor = app_api.RepairExecutor(root)
        app_api._maintenance_approval_service = app_api.MaintenanceApprovalService(
            app_api.ApprovalStore(ttl_seconds=120)
        )
        token = app_api.maintenance_sessions.issue("test-owner")["access_token"]
        return root, token

    def _create_repair_test_proposal(self, token, replacement="VALUE = 2"):
        patch_text = (
            "--- a/sample.py\n"
            "+++ b/sample.py\n"
            "@@ -1 +1 @@\n"
            "-VALUE = 1\n"
            "+" + replacement + "\n"
        )
        return self.request("POST", "/maintenance/repair/proposals", {
            "issue_id": "api-repair-test",
            "title": "Repair sample value",
            "why": "The sample value is incorrect.",
            "how": "Replace the incorrect value with the expected value.",
            "critical_outcomes": ["The sample module imports successfully."],
            "affected_files": ["sample.py"],
            "patch": patch_text,
            "verification_steps": ["Run the repository regression suite."],
            "recovery_plan": "Restore the verified backup if checks fail.",
        }, token=token)

    def test_maintenance_repair_proposal_requires_workshop_session(self):
        with patch.object(app_api._maintenance_repair_engine, "prepare_proposal") as prepare:
            status, result = self.request(
                "POST", "/maintenance/repair/proposals",
                {"issue_id": "unauthorized"}, token="invalid",
            )
        self.assertEqual(status, 401)
        prepare.assert_not_called()

    def test_maintenance_repair_proposal_is_read_only_and_listed_for_owner(self):
        root, token = self._repair_test_context()
        status, result = self._create_repair_test_proposal(token)
        self.assertEqual(status, 200)
        self.assertTrue(result["success"])
        self.assertEqual((root / "sample.py").read_text("utf-8"), "VALUE = 1\n")
        status, listed = self.request(
            "GET", "/maintenance/repair/proposals", token=token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["proposals"]), 1)
        self.assertEqual(
            listed["proposals"][0]["proposal_id"],
            result["proposal"]["proposal_id"],
        )

    def test_maintenance_repair_approval_and_execution_run_regression_suite(self):
        root, token = self._repair_test_context()
        status, created = self._create_repair_test_proposal(token)
        self.assertEqual(status, 200)
        proposal_id = created["proposal"]["proposal_id"]

        status, approval = self.request(
            "POST", "/maintenance/repair/approve",
            {"proposal_id": proposal_id}, token=token,
        )
        self.assertEqual(status, 200)
        self.assertTrue(approval["approval_token"])

        status, executed = self.request(
            "POST", "/maintenance/repair/execute",
            {"proposal_id": proposal_id, "approval_token": approval["approval_token"]},
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(executed["status"], "APPLIED_VERIFIED")
        self.assertTrue(executed["backup_verified"])
        self.assertTrue(executed["verification"]["python_regression_suite"])
        self.assertEqual((root / "sample.py").read_text("utf-8"), "VALUE = 2\n")

    def test_maintenance_repair_expired_approval_is_rejected_without_writing(self):
        root, token = self._repair_test_context()
        status, created = self._create_repair_test_proposal(token)
        self.assertEqual(status, 200)
        proposal_id = created["proposal"]["proposal_id"]
        status, approval = self.request(
            "POST", "/maintenance/repair/approve",
            {"proposal_id": proposal_id}, token=token,
        )
        self.assertEqual(status, 200)

        clock = app_api._maintenance_approval_service._store._clock
        app_api._maintenance_approval_service._store._clock = lambda: clock() + 121
        status, result = self.request(
            "POST", "/maintenance/repair/execute",
            {"proposal_id": proposal_id, "approval_token": approval["approval_token"]},
            token=token,
        )
        self.assertEqual(status, 409)
        self.assertEqual((root / "sample.py").read_text("utf-8"), "VALUE = 1\n")

    def test_maintenance_repair_failed_verification_rolls_back_source(self):
        root, token = self._repair_test_context()
        status, created = self._create_repair_test_proposal(token, "def broken(:")
        self.assertEqual(status, 200)
        proposal_id = created["proposal"]["proposal_id"]
        status, approval = self.request(
            "POST", "/maintenance/repair/approve",
            {"proposal_id": proposal_id}, token=token,
        )
        self.assertEqual(status, 200)

        status, result = self.request(
            "POST", "/maintenance/repair/execute",
            {"proposal_id": proposal_id, "approval_token": approval["approval_token"]},
            token=token,
        )
        self.assertEqual(status, 409)
        self.assertIn("verification failed", result["error"].lower())
        self.assertEqual((root / "sample.py").read_text("utf-8"), "VALUE = 1\n")


    def test_maintenance_repair_regression_failure_rolls_back_source(self):
        root, token = self._repair_test_context()
        (root / "tests" / "test_sample.py").write_text(
            "from sample import VALUE\n\ndef test_regression_expectation():\n    assert VALUE == 1\n",
            encoding="utf-8",
        )
        status, created = self._create_repair_test_proposal(token)
        self.assertEqual(status, 200)
        proposal_id = created["proposal"]["proposal_id"]
        status, approval = self.request(
            "POST", "/maintenance/repair/approve",
            {"proposal_id": proposal_id}, token=token,
        )
        self.assertEqual(status, 200)

        status, result = self.request(
            "POST", "/maintenance/repair/execute",
            {"proposal_id": proposal_id, "approval_token": approval["approval_token"]},
            token=token,
        )
        self.assertEqual(status, 409)
        self.assertEqual(result["error"], "Post-repair verification failed.")
        self.assertEqual((root / "sample.py").read_text("utf-8"), "VALUE = 1\n")

    def test_maintenance_repair_expired_proposal_cannot_be_approved(self):
        _, token = self._repair_test_context()
        status, created = self._create_repair_test_proposal(token)
        self.assertEqual(status, 200)
        proposal_id = created["proposal"]["proposal_id"]
        with app_api._maintenance_proposals_lock:
            app_api._maintenance_proposals[proposal_id]["created_at"] = app_api.time.time() - 601

        status, result = self.request(
            "POST", "/maintenance/repair/approve",
            {"proposal_id": proposal_id}, token=token,
        )
        self.assertEqual(status, 404)


    def test_openrouter_preview_and_generation_require_separate_explicit_consent(self):
        temporary = tempfile.TemporaryDirectory()
        root = Path(temporary.name)
        (root / "src" / "maintenance").mkdir(parents=True)
        (root / "src" / "maintenance" / "sample.py").write_text("VALUE = 1\\n", encoding="utf-8")
        old_engine = app_api._maintenance_repair_engine
        old_provider = app_api._maintenance_openrouter_repair
        calls = []
        generated = {
            "issue_id": "api.openrouter.test",
            "title": "Correct sample value",
            "why": "The sample constant is wrong.",
            "how": "Change the constant to 2.",
            "critical_outcomes": ["The expected value is restored."],
            "affected_files": ["src/maintenance/sample.py"],
            "patch": "--- a/src/maintenance/sample.py\\n+++ b/src/maintenance/sample.py\\n@@ -1 +1 @@\\n-VALUE = 1\\n+VALUE = 2\\n",
            "verification_steps": ["Run the existing regression suite."],
            "recovery_plan": "Restore the verified backup if verification fails.",
        }
        def provider_call(**kwargs):
            calls.append(kwargs)
            import json
            return json.dumps(generated)
        app_api._maintenance_repair_engine = app_api.RepairEngine(root)
        app_api._maintenance_openrouter_repair = app_api.OpenRouterRepairService(root, provider_call=provider_call)
        self.addCleanup(lambda: setattr(app_api, "_maintenance_repair_engine", old_engine))
        self.addCleanup(lambda: setattr(app_api, "_maintenance_openrouter_repair", old_provider))
        self.addCleanup(temporary.cleanup)
        token = app_api.maintenance_sessions.issue("test-owner")["access_token"]

        with patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}):
            status, preview = self.request("POST", "/maintenance/repair/ai/preview", {
                "issue_summary": "Fix sample constant",
                "selected_files": ["src/maintenance/sample.py"],
                "diagnostic_facts": [],
            }, token=token)
            self.assertEqual(status, 200)
            self.assertEqual(calls, [])
            self.assertNotIn("content", preview["files"][0])

            status, rejected = self.request("POST", "/maintenance/repair/ai/generate", {
                "preview_id": preview["preview_id"],
                "sharing_digest": preview["sharing_digest"],
                "share_with_provider": False,
            }, token=token)
            self.assertEqual(status, 400)
            self.assertEqual(calls, [])

            status, result = self.request("POST", "/maintenance/repair/ai/generate", {
                "preview_id": preview["preview_id"],
                "sharing_digest": preview["sharing_digest"],
                "share_with_provider": True,
            }, token=token)
        self.assertEqual(status, 200)
        self.assertEqual(result["provider"], "openrouter")
        self.assertEqual(len(calls), 1)
        self.assertEqual(list(calls[0]["files"]), ["src/maintenance/sample.py"])
        self.assertEqual(result["proposal"]["affected_files"], ["src/maintenance/sample.py"])
        self.assertEqual((root / "src" / "maintenance" / "sample.py").read_text("utf-8"), "VALUE = 1\\n")

    def test_openrouter_repair_routes_require_workshop_authentication(self):
        with patch.object(app_api._maintenance_openrouter_repair, "create_preview") as preview:
            status, result = self.request("POST", "/maintenance/repair/ai/preview", {
                "issue_summary": "test", "selected_files": ["src/app.py"],
            }, token="invalid")
        self.assertEqual(status, 401)
        preview.assert_not_called()

if __name__ == "__main__":
    unittest.main()
