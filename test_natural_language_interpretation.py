"""Regression tests for natural-language intent interpretation instructions."""
import unittest

from src.action_brain import ActionBrain


VALID_NOT_ACTION = (
    '{"status":"not_action","message":"This is a chat request.",'
    '"steps":[],"missing_fields":[]}'
)


class NaturalLanguageInterpretationPromptTests(unittest.TestCase):
    def capture_prompt(self, request):
        captured = {}

        def provider(prompt, history):
            captured["prompt"] = prompt
            return VALID_NOT_ACTION

        ActionBrain(providers=[("test", provider)]).plan(request)
        return captured["prompt"].lower()

    def test_prompt_handles_informal_language_typos_and_synonyms(self):
        prompt = self.capture_prompt("plz launch yt")
        self.assertIn("slang", prompt)
        self.assertIn("misspellings", prompt)
        self.assertIn("synonyms", prompt)
        self.assertIn("not literal wording", prompt)

    def test_prompt_checks_negation_and_hypothetical_language(self):
        prompt = self.capture_prompt("what if I open YouTube?")
        self.assertIn("respect negation", prompt)
        self.assertIn("hypothetical examples", prompt)
        self.assertIn("not permission to perform", prompt)

    def test_prompt_requires_clarification_for_unresolved_references(self):
        prompt = self.capture_prompt("do it")
        self.assertIn("clear referent", prompt)
        self.assertIn("ask a concise clarification", prompt)
        self.assertIn("genuinely ambiguous", prompt)

    def test_prompt_distinguishes_action_from_discussion(self):
        prompt = self.capture_prompt("how do I open YouTube?")
        self.assertIn("discussion, advice, explanation", prompt)
        self.assertIn("not a request to open it", prompt)

    def test_prompt_preserves_constraints_and_protects_consequential_values(self):
        prompt = self.capture_prompt("send a message")
        self.assertIn("preserve explicit limits", prompt)
        self.assertIn("never guess", prompt)
        self.assertIn("recipients", prompt)

    def test_natural_language_improvement_does_not_grant_execution_authority(self):
        prompt = self.capture_prompt("open YouTube")
        self.assertIn("do not execute tools", prompt)
        self.assertIn("owner approval", prompt)
        self.assertIn("select only tool ids", prompt)


if __name__ == "__main__":
    unittest.main()
