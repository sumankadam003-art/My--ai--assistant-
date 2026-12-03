import logging

from groq_brain import ask_groq
from gemini_brain import ask_gemini

logger = logging.getLogger(__name__)


class NehaGateway:
    """Central gateway that applies privacy rules before remote AI inference."""

    def __init__(self):
        # Gemini is the primary conversational model; Groq is the fallback.
        self.providers = [
            ("gemini", ask_gemini),
            ("groq", ask_groq),
        ]

    def ask(self, prompt, history=None, user_id=None):
        """Send only the current message to remote providers; never export memory/history."""

        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Prompt must be a non-empty string.")

        if history is None:
            history = []
        elif not isinstance(history, list):
            raise ValueError("History must be a list.")
        else:
            history = [
                item for item in history
                if isinstance(item, dict)
                and item.get("role") in ("user", "assistant")
                and isinstance(item.get("content"), str)
                and item["content"].strip()
            ][-40:]

        # Privacy policy: do not retrieve saved memories for remote inference and
        # do not forward prior conversation turns. The current prompt is still
        # sent to the selected external provider.
        shared_prompt = (
            "NEHA'S RESPONSE RULES:\n"
            "- Never invent personal memories, places, events, or conversations.\n"
            "- Never present guesses as facts or saved memories.\n"
            "- If you do not know something, say so honestly.\n"
            "- Be warm, respectful, friendly, and concise.\n"
            "\nUser message:\n" + prompt
        )
        for name, provider in self.providers:
            try:
                answer = provider(shared_prompt, [])
                if not isinstance(answer, str) or not answer.strip():
                    raise ValueError("Provider returned an empty or invalid response.")
                return answer.strip()
            except Exception as error:
                print(
                    f"Neha: {name} failed "
                    f"({type(error).__name__}); trying the next provider."
                )

        return (
            "I'm temporarily unable to reach my online AI providers. "
            "Your local memories remain saved."
        )
