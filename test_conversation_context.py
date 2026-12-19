import unittest

from src.conversation_context import (
    MAX_CONTEXT_MESSAGES,
    format_memory_context,
    select_relevant_history,
    select_relevant_memories,
)


class ConversationContextTests(unittest.TestCase):
    def test_keeps_recent_messages_and_caps_context(self):
        history = [
            {"role": "user", "content": f"Old unrelated topic number {i}"}
            for i in range(30)
        ]
        selected = select_relevant_history("new question", history)
        self.assertLessEqual(len(selected), MAX_CONTEXT_MESSAGES)
        self.assertEqual(selected[-1]["content"], "Old unrelated topic number 29")

    def test_preserves_newest_messages_when_history_exceeds_character_budget(self):
        history = [
            {"role": "user", "content": "x" * 1800}
            for _ in range(8)
        ]
        selected = select_relevant_history("new request", history)
        self.assertLessEqual(sum(len(item["content"]) for item in selected), 9000)
        self.assertEqual(selected[-1]["content"], history[-1]["content"])
        self.assertGreaterEqual(len(selected), 1)

    def test_retrieves_older_relevant_exchange(self):
        history = [
            {"role": "user", "content": "My project is named Neha and uses Supabase cloud memory."},
            {"role": "assistant", "content": "Neha stores selected memories in Supabase."},
        ] + [
            {"role": "user", "content": f"Unrelated daily topic {i}"}
            for i in range(12)
        ]
        selected = select_relevant_history("How does Neha use Supabase memory?", history)
        contents = " ".join(item["content"] for item in selected)
        self.assertIn("project is named Neha", contents)
        self.assertIn("Unrelated daily topic 11", contents)

    def test_does_not_retrieve_unrelated_old_exchange(self):
        history = [
            {"role": "user", "content": "My favorite color is teal."},
            {"role": "assistant", "content": "I will remember teal is your favorite color."},
        ] + [
            {"role": "user", "content": f"Recent discussion about work {i}"}
            for i in range(10)
        ]
        selected = select_relevant_history("Explain Python dictionaries", history)
        contents = " ".join(item["content"] for item in selected)
        self.assertNotIn("favorite color is teal", contents)

    def test_retrieves_only_relevant_saved_memories(self):
        memories = [
            {"memory": "User is building Neha AI in Termux.", "category": "project"},
            {"memory": "User prefers concise practical answers.", "category": "preference"},
            {"memory": "User likes mangoes.", "category": "food"},
        ]
        selected = select_relevant_memories("Help debug Neha AI in Termux", memories)
        self.assertEqual(len(selected), 1)
        self.assertIn("Neha AI", selected[0]["memory"])

    def test_broad_memory_request_returns_saved_memories(self):
        memories = [
            {"memory": "User is building Neha AI.", "category": "project"},
            {"memory": "User prefers concise answers.", "category": "preference"},
        ]
        selected = select_relevant_memories("What do you remember about me?", memories)
        self.assertEqual(len(selected), 2)
        self.assertIn("RELEVANT SAVED USER MEMORIES", format_memory_context(selected))

    def test_broad_memory_request_excludes_internal_test_records(self):
        memories = [
            {"memory": "User is building Neha AI.", "category": "project"},
            {"memory": "Neha cloud connection test 123", "category": "connection_test"},
            {"memory": "The secret test colour is violet 456", "category": "recall_test"},
            {"memory": "User prefers concise answers.", "category": "preference"},
            {"memory": "Internal debug trace", "category": "debug"},
        ]
        selected = select_relevant_memories("What do you remember about me?", memories)
        contents = " ".join(item["memory"] for item in selected)
        self.assertIn("User is building Neha AI.", contents)
        self.assertIn("User prefers concise answers.", contents)
        self.assertNotIn("connection test", contents.lower())
        self.assertNotIn("violet", contents.lower())
        self.assertNotIn("debug trace", contents.lower())


if __name__ == "__main__":
    unittest.main()
