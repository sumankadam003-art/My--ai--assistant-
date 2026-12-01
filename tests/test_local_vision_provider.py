import unittest

from src.app_connectors.vision import LocalOllamaVisionProvider


class FakeResponse:
    def raise_for_status(self): pass
    def json(self):
        return {"message": {"content": '{"screen_state":"home","elements":[]}'}}


class FakeClient:
    def __init__(self): self.request = None
    def post(self, url, *, json, timeout):
        self.request = (url, json, timeout)
        return FakeResponse()


class LocalVisionProviderTests(unittest.TestCase):
    def test_rejects_non_loopback_endpoint(self):
        with self.assertRaisesRegex(ValueError, "plain HTTP"):
            LocalOllamaVisionProvider("llava", base_url="https://example.com")
    def test_posts_image_to_local_ollama_and_parses_json(self):
        client = FakeClient()
        provider = LocalOllamaVisionProvider("llava", client=client)
        result = provider.analyse(
            b"png-bytes", package_name="com.example.app", captured_at=1,
            screen_width=100, screen_height=200,
        )
        self.assertEqual(result["screen_state"], "home")
        self.assertEqual(client.request[0], "http://127.0.0.1:11434/api/chat")
        self.assertEqual(client.request[1]["model"], "llava")
        self.assertTrue(client.request[1]["messages"][0]["images"])


if __name__ == "__main__":
    unittest.main()
