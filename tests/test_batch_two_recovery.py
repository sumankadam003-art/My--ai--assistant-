import tempfile
import unittest
from pathlib import Path

from src.control_plane.execution_journal import PersistentExecutionJournal


class BatchTwoRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "journal.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_started_task_becomes_uncertain_after_restart_without_retry(self):
        first = PersistentExecutionJournal(self.path)
        first.record("owner", "task-crashed", "planned", action="send_sms")
        first.record("owner", "task-crashed", "approved", action="send_sms")
        first.record("owner", "task-crashed", "started", action="send_sms")

        recovered = PersistentExecutionJournal(self.path)
        events = recovered.list_for_owner("owner")
        self.assertEqual(events[-1]["status"], "uncertain")
        self.assertEqual(events[-1]["verification"], "unverified")
        self.assertEqual([event["status"] for event in events].count("started"), 1)

        # A second restart must not add another recovery event or retry anything.
        restarted_again = PersistentExecutionJournal(self.path)
        self.assertEqual(
            [event["status"] for event in restarted_again.list_for_owner("owner")].count("uncertain"),
            1,
        )

    def test_android_handoff_feedback_is_explicit_and_not_overstated(self):
        journal = PersistentExecutionJournal(self.path)
        journal.record("owner", "task-sms", "planned", action="send_sms")
        journal.record("owner", "task-sms", "approved", action="send_sms")
        journal.record("owner", "task-sms", "started", action="send_sms")
        journal.record("owner", "task-sms", "handoff", action="send_sms",
                       verification="unverified")
        event = journal.record("owner", "task-sms", "submitted_unverified",
                               verification="unverified")
        self.assertEqual(event["status"], "submitted_unverified")
        self.assertEqual(event["verification"], "unverified")
        with self.assertRaises(ValueError):
            journal.record("owner", "task-sms", "verified")

    def test_feedback_cannot_cross_owner_or_skip_handoff_state(self):
        journal = PersistentExecutionJournal(self.path)
        journal.record("owner-a", "task-1", "planned")
        journal.record("owner-a", "task-1", "approved")
        journal.record("owner-a", "task-1", "started")
        with self.assertRaises(ValueError):
            journal.record("owner-a", "task-1", "submitted_unverified")
        with self.assertRaises(ValueError):
            journal.record("owner-b", "task-1", "submitted_unverified")


if __name__ == "__main__":
    unittest.main()
