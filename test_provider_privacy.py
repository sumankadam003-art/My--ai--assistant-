import json
import unittest
from unittest.mock import patch

from src import gemini_brain, groq_brain


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return self.payload


class ProviderPrivacyTests(unittest.TestCase):
    def test_gemini_discards_directly_supplied_history(self):
        response = FakeResponse({
            "candidates": [{
                "content": {"parts": [{"text": "Gemini answer"}]},
                "finishReason": "STOP",
            }]
        })
        with patch("pathlib.Path.read_text", return_value="GEMINI_API_KEY=test"), patch(
            "src.gemini_brain.urllib.request.urlopen", return_value=response
        ) as urlopen:
            answer = gemini_brain.ask_gemini(
                "CURRENT_MESSAGE",
                [{"role": "user", "content": "PRIVATE_HISTORY_MARKER"}],
            )

        sent = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(answer, "Gemini answer")
        self.assertEqual(len(sent["contents"]), 1)
        self.assertIn("CURRENT_MESSAGE", sent["contents"][0]["parts"][0]["text"])
        self.assertNotIn("PRIVATE_HISTORY_MARKER", json.dumps(sent))
        self.assertEqual(urlopen.call_args.kwargs["timeout"], gemini_brain.PROVIDER_TIMEOUT_SECONDS)
        system_text = sent["messages"][0]["content"]
        self.assertIn("Understand intent rather than literal wording", system_text)
        self.assertIn("ask one focused clarification", system_text)
        self.assertIn("state uncertainty", system_text)
        system_text = sent["systemInstruction"]["parts"][0]["text"]
        self.assertIn("Understand intent rather than literal wording", system_text)
        self.assertIn("ask one focused clarification", system_text)
        self.assertIn("state uncertainty", system_text)

    def test_groq_discards_directly_supplied_history(self):
        response = FakeResponse({
            "choices": [{"message": {"content": "Groq answer"}}]
        })
        with patch("pathlib.Path.read_text", return_value="GROQ_API_KEY=test"), patch(
            "src.groq_brain.urllib.request.urlopen", return_value=response
        ) as urlopen:
            answer = groq_brain.ask_groq(
                "CURRENT_MESSAGE",
                [{"role": "user", "content": "PRIVATE_HISTORY_MARKER"}],
            )

        sent = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(answer, "Groq answer")
        self.assertEqual(len(sent["messages"]), 2)
        self.assertIn("CURRENT_MESSAGE", sent["messages"][-1]["content"])
        self.assertNotIn("PRIVATE_HISTORY_MARKER", json.dumps(sent))
        self.assertEqual(urlopen.call_args.kwargs["timeout"], groq_brain.PROVIDER_TIMEOUT_SECONDS)


if __name__ == "__main__":
    unittest.main()
