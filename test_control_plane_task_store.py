import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from src.control_plane.task_store import PersistentPendingPlanStore


class PersistentPendingPlanStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "pending.json"

    def tearDown(self):
        self.temp.cleanup()

    def plan(self, expires_at=None):
        return {
            "plan_id": "opaque-plan-id",
            "steps": [{"action": "open youtube", "arguments": {}}],
            "expires_at": expires_at if expires_at is not None else time.time() + 60,
        }

    def test_plan_survives_store_recreation(self):
        first = PersistentPendingPlanStore(self.path)
        first["owner-1"] = self.plan()
        second = PersistentPendingPlanStore(self.path)
        self.assertEqual(second.get("owner-1")["plan_id"], "opaque-plan-id")

    def test_plans_are_isolated_by_owner(self):
        store = PersistentPendingPlanStore(self.path)
        store["owner-1"] = self.plan()
        store["owner-2"] = {**self.plan(), "plan_id": "another-plan"}
        self.assertEqual(len(store), 2)
        store.pop("owner-1")
        restarted = PersistentPendingPlanStore(self.path)
        self.assertIsNone(restarted.get("owner-1"))
        self.assertEqual(restarted.get("owner-2")["plan_id"], "another-plan")

    def test_expired_plan_is_discarded_after_restart(self):
        store = PersistentPendingPlanStore(self.path)
        store["owner-1"] = self.plan(time.time() - 1)
        restarted = PersistentPendingPlanStore(self.path)
        self.assertIsNone(restarted.get("owner-1"))

    def test_malformed_file_fails_closed(self):
        self.path.write_text("{not valid json", encoding="utf-8")
        store = PersistentPendingPlanStore(self.path)
        self.assertEqual(len(store), 0)

    def test_non_object_file_fails_closed(self):
        self.path.write_text(json.dumps(["not", "a", "mapping"]), encoding="utf-8")
        store = PersistentPendingPlanStore(self.path)
        self.assertEqual(len(store), 0)

    def test_clear_persists_empty_store(self):
        store = PersistentPendingPlanStore(self.path)
        store["owner-1"] = self.plan()
        store.clear()
        self.assertEqual(len(PersistentPendingPlanStore(self.path)), 0)

    def test_invalid_owner_or_plan_is_rejected(self):
        store = PersistentPendingPlanStore(self.path)
        with self.assertRaises(ValueError):
            store[""] = self.plan()
        with self.assertRaises(ValueError):
            store["owner-1"] = []

    def test_persisted_file_is_private_where_supported(self):
        store = PersistentPendingPlanStore(self.path)
        store["owner-1"] = self.plan()
        if hasattr(os, "stat") and os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
