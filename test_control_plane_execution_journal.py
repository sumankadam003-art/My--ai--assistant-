import json
import os
import tempfile
import unittest
from pathlib import Path

from src.control_plane.execution_journal import PersistentExecutionJournal


class PersistentExecutionJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "journal.json"
        self.journal = PersistentExecutionJournal(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_lifecycle_persists_across_restart(self):
        for status in ("planned", "approved", "started", "handoff", "verified"):
            self.journal.record("owner-a", "task-1", status,
                                action="open youtube",
                                verification="verified" if status == "verified" else None)
        events = PersistentExecutionJournal(self.path).list_for_owner("owner-a")
        self.assertEqual([e["status"] for e in events],
                         ["planned", "approved", "started", "handoff", "verified"])

    def test_rejects_skipped_or_invalid_transitions(self):
        with self.assertRaises(ValueError):
            self.journal.record("owner-a", "task-1", "started")
        self.journal.record("owner-a", "task-1", "planned")
        self.journal.record("owner-a", "task-1", "approved")
        self.journal.record("owner-a", "task-1", "started")
        self.journal.record("owner-a", "task-1", "uncertain")
        with self.assertRaises(ValueError):
            self.journal.record("owner-a", "task-1", "started")

    def test_owner_isolation_and_limit_validation(self):
        self.journal.record("owner-a", "task-1", "planned")
        self.journal.record("owner-b", "task-2", "planned")
        self.assertEqual(len(self.journal.list_for_owner("owner-a")), 1)
        self.assertEqual(len(self.journal.list_for_owner("owner-c")), 0)
        with self.assertRaises(ValueError):
            self.journal.list_for_owner("owner-a", 0)

    def test_journal_does_not_accept_sensitive_payload_fields(self):
        event = self.journal.record("owner-a", "task-1", "planned",
                                    action="open youtube")
        self.assertNotIn("arguments", event)
        self.assertNotIn("approval_token", event)
        self.assertNotIn("prompt", event)

    def test_corrupt_file_fails_closed(self):
        self.path.write_text(json.dumps([{"bad": "event"}]), encoding="utf-8")
        self.assertEqual(PersistentExecutionJournal(self.path).list_for_owner("owner-a"), [])

    def test_file_permissions_are_private_where_supported(self):
        self.journal.record("owner-a", "task-1", "planned")
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
