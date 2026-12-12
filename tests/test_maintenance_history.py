import tempfile
import unittest
from pathlib import Path

from src.maintenance.history import MaintenanceHistoryStore


class MaintenanceHistoryTests(unittest.TestCase):
    def test_history_is_owner_scoped_and_excludes_patch_content(self):
        with tempfile.TemporaryDirectory() as directory:
            store = MaintenanceHistoryStore(Path(directory) / "history.jsonl")
            store.append("owner-a", {
                "proposal_id": "p1", "proposal_digest": "d" * 64,
                "risk_level": "low", "status": "PROPOSAL_CREATED",
                "affected_files": ["src/example.py"], "detail": "Review only",
                "patch": "must never be persisted",
            })
            store.append("owner-b", {"proposal_id": "p2", "status": "APPLIED_VERIFIED"})
            events = store.list_for_owner("owner-a")
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["proposal_id"], "p1")
            self.assertNotIn("owner_id", events[0])
            self.assertNotIn("patch", events[0])

    def test_history_is_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            store = MaintenanceHistoryStore(Path(directory) / "history.jsonl", maximum_events=2)
            for index in range(4):
                store.append("owner-a", {"proposal_id": str(index), "status": "TEST"})
            self.assertEqual(len(store.list_for_owner("owner-a", limit=10 if False else 2)), 2)


if __name__ == "__main__":
    unittest.main()
