import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch

import httpx

from src import app_api, cloud_memory


class CloudMemoryUnitTests(unittest.TestCase):
    def setUp(self):
        self.settings = (
            patch.object(cloud_memory, "SUPABASE_URL", "https://supabase.example"),
            patch.object(cloud_memory, "SUPABASE_SERVICE_ROLE_KEY", "test-service-key"),
            patch.object(cloud_memory, "NEHA_CLOUD_OWNER_ID", "configured-owner"),
        )
        for item in self.settings:
            item.start()
            self.addCleanup(item.stop)

    def response(self, status_code=200, payload=None, json_error=None):
        response = Mock()
        response.status_code = status_code
        if json_error is not None:
            response.json.side_effect = json_error
        else:
            response.json.return_value = payload
        return response

    def test_configuration_requires_all_three_settings(self):
        self.assertTrue(cloud_memory.is_configured())
        with patch.object(cloud_memory, "SUPABASE_URL", ""):
            self.assertFalse(cloud_memory.is_configured())
        with patch.object(cloud_memory, "SUPABASE_SERVICE_ROLE_KEY", ""):
            self.assertFalse(cloud_memory.is_configured())
        with patch.object(cloud_memory, "NEHA_CLOUD_OWNER_ID", ""):
            self.assertFalse(cloud_memory.is_configured())

    def test_service_role_headers_are_backend_only(self):
        headers = cloud_memory._headers()
        self.assertEqual(headers["apikey"], "test-service-key")
        self.assertEqual(headers["Authorization"], "Bearer test-service-key")
        self.assertEqual(headers["Content-Type"], "application/json")

    def test_find_rejects_wrong_owner_and_invalid_memory_without_http(self):
        with patch.object(cloud_memory.httpx, "get") as get:
            self.assertIsNone(cloud_memory.find_cloud_memory("other-owner", "fact"))
            self.assertIsNone(cloud_memory.find_cloud_memory("configured-owner", "  "))
            self.assertIsNone(cloud_memory.find_cloud_memory("configured-owner", None))
        get.assert_not_called()

    def test_find_returns_true_for_matching_record(self):
        with patch.object(cloud_memory.httpx, "get", return_value=self.response(payload=[{"id": 7}])) as get:
            result = cloud_memory.find_cloud_memory("configured-owner", "  fact  ")
        self.assertIs(result, True)
        self.assertEqual(get.call_args.kwargs["params"]["memory"], "eq.fact")
        self.assertEqual(get.call_args.kwargs["params"]["user_id"], "eq.configured-owner")

    def test_find_returns_false_when_record_is_absent(self):
        with patch.object(cloud_memory.httpx, "get", return_value=self.response(payload=[])):
            self.assertIs(cloud_memory.find_cloud_memory("configured-owner", "fact"), False)

    def test_find_fails_closed_for_http_status_or_malformed_payload(self):
        for response in (
            self.response(status_code=503, payload=[]),
            self.response(payload={"unexpected": "object"}),
            self.response(payload=[{"missing": "id"}]),
            self.response(json_error=ValueError("bad json")),
        ):
            with self.subTest(response=response), patch.object(cloud_memory.httpx, "get", return_value=response):
                self.assertIsNone(cloud_memory.find_cloud_memory("configured-owner", "fact"))

    def test_find_fails_closed_for_transport_error(self):
        with patch.object(cloud_memory.httpx, "get", side_effect=httpx.ConnectError("offline")):
            self.assertIsNone(cloud_memory.find_cloud_memory("configured-owner", "fact"))

    def test_save_rejects_invalid_owner_memory_and_category(self):
        with patch.object(cloud_memory, "find_cloud_memory") as find, patch.object(cloud_memory.httpx, "post") as post:
            self.assertFalse(cloud_memory.save_cloud_memory("other-owner", "fact"))
            self.assertFalse(cloud_memory.save_cloud_memory("configured-owner", " "))
            self.assertFalse(cloud_memory.save_cloud_memory("configured-owner", None))
            self.assertFalse(cloud_memory.save_cloud_memory("configured-owner", "fact", category=None))
            self.assertFalse(cloud_memory.save_cloud_memory("configured-owner", "fact", category="x" * 101))
        find.assert_not_called()
        post.assert_not_called()

    def test_save_is_idempotent_when_lookup_finds_existing_memory(self):
        with patch.object(cloud_memory, "find_cloud_memory", return_value=True) as find, patch.object(cloud_memory.httpx, "post") as post:
            self.assertTrue(cloud_memory.save_cloud_memory("configured-owner", " fact "))
        find.assert_called_once_with("configured-owner", "fact")
        post.assert_not_called()

    def test_save_does_not_insert_when_lookup_fails(self):
        with patch.object(cloud_memory, "find_cloud_memory", return_value=None), patch.object(cloud_memory.httpx, "post") as post:
            self.assertFalse(cloud_memory.save_cloud_memory("configured-owner", "fact"))
        post.assert_not_called()

    def test_save_inserts_only_after_absent_lookup(self):
        with patch.object(cloud_memory, "find_cloud_memory", return_value=False), patch.object(
            cloud_memory.httpx, "post", return_value=self.response(status_code=201)
        ) as post:
            self.assertTrue(cloud_memory.save_cloud_memory("configured-owner", " fact ", "personal"))
        self.assertEqual(post.call_args.kwargs["json"], {
            "user_id": "configured-owner", "memory": "fact", "category": "personal",
        })
        self.assertEqual(post.call_args.kwargs["headers"]["Prefer"], "return=minimal")

    def test_save_accepts_documented_success_statuses_and_rejects_other_status(self):
        for status, expected in ((200, True), (201, True), (204, True), (400, False), (500, False)):
            with self.subTest(status=status), patch.object(
                cloud_memory, "find_cloud_memory", return_value=False
            ), patch.object(cloud_memory.httpx, "post", return_value=self.response(status_code=status)):
                self.assertIs(cloud_memory.save_cloud_memory("configured-owner", "fact"), expected)

    def test_save_fails_closed_on_transport_error(self):
        with patch.object(cloud_memory, "find_cloud_memory", return_value=False), patch.object(
            cloud_memory.httpx, "post", side_effect=httpx.ConnectError("offline")
        ):
            self.assertFalse(cloud_memory.save_cloud_memory("configured-owner", "fact"))

    def test_load_rejects_wrong_owner_without_http(self):
        with patch.object(cloud_memory.httpx, "get") as get:
            self.assertIsNone(cloud_memory.load_cloud_memories("other-owner"))
        get.assert_not_called()

    def test_load_clamps_limit_and_scopes_to_configured_owner(self):
        with patch.object(cloud_memory.httpx, "get", return_value=self.response(payload=[{"id": 1}])) as get:
            self.assertEqual(cloud_memory.load_cloud_memories("configured-owner", 900), [{"id": 1}])
        params = get.call_args.kwargs["params"]
        self.assertEqual(params["limit"], 500)
        self.assertEqual(params["user_id"], "eq.configured-owner")
        self.assertEqual(params["order"], "created_at.desc")

    def test_load_clamps_low_limit_and_rejects_non_numeric_limit(self):
        with patch.object(cloud_memory.httpx, "get", return_value=self.response(payload=[])) as get:
            self.assertEqual(cloud_memory.load_cloud_memories("configured-owner", 0), [])
        self.assertEqual(get.call_args.kwargs["params"]["limit"], 1)
        self.assertIsNone(cloud_memory.load_cloud_memories("configured-owner", "invalid"))

    def test_load_fails_closed_for_http_error_malformed_json_and_non_list(self):
        for response in (
            self.response(status_code=503, payload=[]),
            self.response(json_error=ValueError("bad json")),
            self.response(payload={"unexpected": "object"}),
        ):
            with self.subTest(response=response), patch.object(cloud_memory.httpx, "get", return_value=response):
                self.assertIsNone(cloud_memory.load_cloud_memories("configured-owner"))

    def test_load_fails_closed_for_transport_error(self):
        with patch.object(cloud_memory.httpx, "get", side_effect=httpx.TimeoutException("timeout")):
            self.assertIsNone(cloud_memory.load_cloud_memories("configured-owner"))


class CloudMemoryAPIIntegrationTests(unittest.TestCase):
    def setUp(self):
        class FakeAuth:
            def verify_session(self, token):
                return {"id": "local-owner"} if token == "valid" else None

        self.auth_patch = patch.object(app_api, "owner_auth", FakeAuth())
        self.auth_patch.start()
        self.addCleanup(self.auth_patch.stop)
        self.owner_patch = patch.object(app_api, "NEHA_CLOUD_OWNER_ID", "configured-cloud-owner")
        self.owner_patch.start()
        self.addCleanup(self.owner_patch.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app_api.NehaAPIHandler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%s" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, body=None, token=None):
        import json
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        data = json.dumps(body or {}).encode()
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        request = Request(self.base + path, data=data, headers=headers, method="POST")
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as error:
            response = error
        return response.code, json.loads(response.read().decode())

    def test_memory_save_and_load_require_login(self):
        with patch.object(app_api, "save_cloud_memory") as save, patch.object(app_api, "load_cloud_memories") as load:
            status, _ = self.request("/memory/save", {"memory": "fact"})
            self.assertEqual(status, 401)
            status, _ = self.request("/memory/load")
            self.assertEqual(status, 401)
        save.assert_not_called()
        load.assert_not_called()

    def test_memory_save_uses_configured_cloud_owner_after_local_auth(self):
        with patch.object(app_api, "save_cloud_memory", return_value=True) as save:
            status, result = self.request(
                "/memory/save", {"memory": "fact", "category": "personal"}, token="valid"
            )
        self.assertEqual(status, 200)
        self.assertTrue(result["success"])
        save.assert_called_once_with("configured-cloud-owner", "fact", "personal")

    def test_memory_save_returns_service_unavailable_on_cloud_failure(self):
        with patch.object(app_api, "save_cloud_memory", return_value=False):
            status, result = self.request("/memory/save", {"memory": "fact"}, token="valid")
        self.assertEqual(status, 503)
        self.assertFalse(result["success"])

    def test_memory_load_uses_configured_cloud_owner_and_propagates_memories(self):
        records = [{"id": 1, "memory": "fact"}]
        with patch.object(app_api, "load_cloud_memories", return_value=records) as load:
            status, result = self.request("/memory/load", token="valid")
        self.assertEqual(status, 200)
        self.assertEqual(result["memories"], records)
        load.assert_called_once_with("configured-cloud-owner")

    def test_memory_load_returns_service_unavailable_on_cloud_failure(self):
        with patch.object(app_api, "load_cloud_memories", return_value=None):
            status, result = self.request("/memory/load", token="valid")
        self.assertEqual(status, 503)
        self.assertFalse(result["success"])


    def test_health_reports_full_cloud_memory_configuration(self):
        from urllib.request import urlopen
        with patch.object(app_api, "is_cloud_memory_configured", return_value=False):
            with urlopen(self.base + "/health", timeout=3) as response:
                import json
                result = json.loads(response.read().decode())
        self.assertFalse(result["cloud_memory_configured"])


if __name__ == "__main__":
    unittest.main()
