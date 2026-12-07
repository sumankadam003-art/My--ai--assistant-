"""End-to-end HTTP tests for Android execution feedback and owner history."""
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from src import app_api
from src.control_plane.execution_journal import PersistentExecutionJournal


class BatchFourWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.journal = PersistentExecutionJournal(self.temp.name + "/journal.json")

        class FakeOwnerAuth:
            owner_id = "owner-a"

            @staticmethod
            def verify_session(token):
                if token == "token-a":
                    return {"id": "owner-a"}
                if token == "token-b":
                    return {"id": "owner-b"}
                return None

        self.auth_patch = patch.object(app_api, "owner_auth", FakeOwnerAuth())
        self.journal_patch = patch.object(app_api, "_execution_journal", self.journal)
        self.auth_patch.start()
        self.journal_patch.start()
        self.addCleanup(self.auth_patch.stop)
        self.addCleanup(self.journal_patch.stop)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app_api.NehaAPIHandler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%s" % self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, method, path, body=None, token=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        request = Request(self.base + path, data=data, headers=headers, method=method)
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as error:
            response = error
        return response.code, json.loads(response.read().decode("utf-8"))

    def seed_handoff(self, task_id, owner="owner-a", action="open youtube"):
        self.journal.record(owner, task_id, "planned", action=action)
        self.journal.record(owner, task_id, "approved", action=action)
        self.journal.record(owner, task_id, "started", action=action)
        self.journal.record(owner, task_id, "handoff", action=action,
                            verification="unverified")

    def test_android_open_feedback_flows_into_owner_execution_history(self):
        self.seed_handoff("task-open")
        status, feedback = self.request(
            "POST", "/execution/feedback",
            {"task_id": "task-open", "outcome": "opened"}, token="token-a",
        )
        self.assertEqual(status, 200)
        self.assertEqual(feedback["event"]["status"], "handoff_opened")
        self.assertIn("not proof", feedback["message"])

        status, history = self.request("GET", "/execution/history", token="token-a")
        self.assertEqual(status, 200)
        self.assertEqual(
            [event["status"] for event in history["events"]],
            ["planned", "approved", "started", "handoff", "handoff_opened"],
        )

    def test_sms_submitted_feedback_never_claims_delivery(self):
        self.seed_handoff("task-sms", action="send_sms")
        status, result = self.request(
            "POST", "/execution/feedback",
            {"task_id": "task-sms", "outcome": "submitted"}, token="token-a",
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["event"]["status"], "submitted_unverified")
        self.assertIn("delivery is not verified", result["message"])

        status, history = self.request("GET", "/execution/history", token="token-a")
        self.assertEqual(status, 200)
        self.assertEqual(history["events"][-1]["status"], "submitted_unverified")

    def test_cancelled_handoff_is_terminal_and_cannot_be_rewritten_as_opened(self):
        self.seed_handoff("task-cancel")
        status, result = self.request(
            "POST", "/execution/feedback",
            {"task_id": "task-cancel", "outcome": "cancelled"}, token="token-a",
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["event"]["status"], "cancelled")

        status, rejected = self.request(
            "POST", "/execution/feedback",
            {"task_id": "task-cancel", "outcome": "opened"}, token="token-a",
        )
        self.assertEqual(status, 409)
        self.assertFalse(rejected["success"])

    def test_feedback_cannot_be_submitted_for_unknown_or_unowned_task(self):
        self.seed_handoff("owner-b-task", owner="owner-b")
        status, result = self.request(
            "POST", "/execution/feedback",
            {"task_id": "owner-b-task", "outcome": "opened"}, token="token-a",
        )
        self.assertEqual(status, 409)
        self.assertFalse(result["success"])

    def test_execution_history_requires_login_and_is_owner_scoped(self):
        self.journal.record("owner-a", "a-task", "planned")
        self.journal.record("owner-b", "b-task", "planned")

        status, denied = self.request("GET", "/execution/history")
        self.assertEqual(status, 401)
        self.assertFalse(denied["success"])

        status, history = self.request("GET", "/execution/history", token="token-a")
        self.assertEqual(status, 200)
        self.assertEqual([event["task_id"] for event in history["events"]], ["a-task"])

    def test_invalid_feedback_is_rejected_without_journal_mutation(self):
        self.seed_handoff("task-invalid")
        before = self.journal.list_for_owner("owner-a")
        status, result = self.request(
            "POST", "/execution/feedback",
            {"task_id": "task-invalid", "outcome": "delivered"}, token="token-a",
        )
        self.assertEqual(status, 400)
        self.assertFalse(result["success"])
        self.assertEqual(self.journal.list_for_owner("owner-a"), before)


if __name__ == "__main__":
    unittest.main()
