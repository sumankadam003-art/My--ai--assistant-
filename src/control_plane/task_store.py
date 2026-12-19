"""Crash-safe persistence for owner-scoped pending action plans.

Only validated plan metadata is stored. Approval receipts and credentials are
never persisted here. Expiry uses wall-clock time so restart does not extend TTL.
"""
import json
import os
from pathlib import Path
import tempfile
from threading import RLock
import time


class PersistentPendingPlanStore:
    """Small dict-compatible store with atomic, owner-scoped JSON persistence."""

    def __init__(self, path=None):
        configured = path or os.environ.get(
            "NEHA_PENDING_PLANS_PATH", "data/pending_chat_plans.json"
        )
        self.path = Path(configured)
        self._lock = RLock()
        self._items = self._load()

    def _load(self):
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError:
            return {}
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            # Fail closed. Do not execute malformed or partially recovered plans.
            return {}
        if not isinstance(data, dict):
            return {}
        clean = {}
        now = time.time()
        for owner_id, item in data.items():
            if (
                isinstance(owner_id, str) and owner_id
                and isinstance(item, dict)
                and isinstance(item.get("plan_id"), str)
                and isinstance(item.get("steps"), list)
                and isinstance(item.get("expires_at"), (int, float))
                and item["expires_at"] > now
            ):
                clean[owner_id] = item
        return clean

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._items, ensure_ascii=False, separators=(",", ":"))
        fd, temp_path = tempfile.mkstemp(
            prefix=".pending-plans-", suffix=".tmp", dir=str(self.path.parent)
        )
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise

    def __getitem__(self, key):
        with self._lock:
            return self._items[key]

    def __setitem__(self, key, value):
        if not isinstance(key, str) or not key or not isinstance(value, dict):
            raise ValueError("Pending plans require an owner ID and object value.")
        with self._lock:
            previous = self._items.get(key)
            self._items[key] = dict(value)
            try:
                self._save()
            except Exception:
                if previous is None:
                    self._items.pop(key, None)
                else:
                    self._items[key] = previous
                raise

    def get(self, key, default=None):
        with self._lock:
            return self._items.get(key, default)

    def pop(self, key, default=None):
        with self._lock:
            if key not in self._items:
                return default
            previous = self._items.pop(key)
            try:
                self._save()
            except Exception:
                self._items[key] = previous
                raise
            return previous

    def clear(self):
        with self._lock:
            previous = self._items
            self._items = {}
            try:
                self._save()
            except Exception:
                self._items = previous
                raise

    def __len__(self):
        with self._lock:
            return len(self._items)
