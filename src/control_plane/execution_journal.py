"""Append-only, owner-scoped execution lifecycle journal.

Records status metadata only; never persist prompts, arguments, credentials,
approval receipts, or provider responses. Uncertain side effects are terminal
until a human reconciles them; this module never retries actions.
"""
import json
import os
from pathlib import Path
import tempfile
from threading import RLock
import time
import uuid


STATUSES = frozenset({
    "planned", "approved", "started", "handoff", "handoff_opened", "submitted_unverified", "verified",
    "failed", "uncertain", "cancelled",
})
_TRANSITIONS = {
    "planned": {"approved", "cancelled", "failed"},
    "approved": {"started", "cancelled", "failed"},
    "started": {"handoff", "verified", "failed", "uncertain"},
    "handoff": {"handoff_opened", "submitted_unverified", "verified", "failed", "uncertain", "cancelled"},
    "handoff_opened": {"submitted_unverified", "verified", "failed", "uncertain", "cancelled"},
    "submitted_unverified": set(), "verified": set(), "failed": set(), "uncertain": set(), "cancelled": set(),
}


class PersistentExecutionJournal:
    """Atomic JSON event log with strict lifecycle transitions."""

    def __init__(self, path=None):
        self.path = Path(path or os.environ.get(
            "NEHA_EXECUTION_JOURNAL_PATH", "data/execution_journal.json"
        ))
        self._lock = RLock()
        self._events = self._load()
        # A process restart means any task left in "started" may have caused
        # a side effect before the crash. Reconcile it as uncertain; never retry.
        self.recover_interrupted()

    def _load(self):
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, json.JSONDecodeError, TypeError):
            return []
        if not isinstance(value, list):
            return []
        # Validate every stored event; corrupt history is not partially trusted.
        required = {"event_id", "owner_id", "task_id", "status", "created_at"}
        if any(
            not isinstance(item, dict) or not required.issubset(item)
            or item.get("status") not in STATUSES
            or not all(isinstance(item.get(k), str) and item[k] for k in
                       ("event_id", "owner_id", "task_id", "status"))
            or not isinstance(item.get("created_at"), (int, float))
            for item in value
        ):
            return []
        return value

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".execution-journal-", suffix=".tmp",
                                    dir=str(self.path.parent))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(self._events, stream, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        except Exception:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise

    def record(self, owner_id, task_id, status, *, action=None, verification=None):
        if not isinstance(owner_id, str) or not owner_id:
            raise ValueError("An owner ID is required.")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("A task ID is required.")
        if status not in STATUSES:
            raise ValueError("Unknown execution status.")
        # Keep the journal deliberately metadata-only.
        if action is not None and (
            not isinstance(action, str) or len(action) > 120
        ):
            raise ValueError("Invalid action metadata.")
        if verification is not None and verification not in {
            "not_performed", "unverified", "verified"
        }:
            raise ValueError("Invalid verification metadata.")
        with self._lock:
            previous = next((e for e in reversed(self._events)
                             if e["owner_id"] == owner_id and e["task_id"] == task_id), None)
            if previous is None:
                if status != "planned":
                    raise ValueError("Execution must begin in planned state.")
            elif status not in _TRANSITIONS[previous["status"]]:
                raise ValueError("Invalid execution state transition.")
            event = {
                "event_id": uuid.uuid4().hex,
                "owner_id": owner_id,
                "task_id": task_id,
                "status": status,
                "created_at": time.time(),
            }
            if action is not None:
                event["action"] = action
            if verification is not None:
                event["verification"] = verification
            self._events.append(event)
            try:
                self._save()
            except Exception:
                self._events.pop()
                raise
            return dict(event)

    def recover_interrupted(self):
        """Mark every crash-interrupted started task uncertain, without retrying it."""
        with self._lock:
            latest = {}
            for event in self._events:
                latest[(event["owner_id"], event["task_id"])] = event
            recovered = []
            for (owner_id, task_id), event in latest.items():
                if event["status"] != "started":
                    continue
                try:
                    recovered.append(self.record(
                        owner_id, task_id, "uncertain",
                        action=event.get("action"), verification="unverified",
                    ))
                except OSError:
                    # Leave the started event intact. A later restart can retry
                    # this metadata reconciliation, but never the original action.
                    continue
            return recovered

    def list_for_owner(self, owner_id, limit=100):
        if not isinstance(owner_id, str) or not owner_id:
            raise ValueError("An owner ID is required.")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Limit must be between 1 and 500.")
        with self._lock:
            return [dict(item) for item in self._events
                    if item["owner_id"] == owner_id][-limit:]
