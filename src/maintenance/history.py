"""Append-only, bounded maintenance activity history without secrets or patch contents."""
import json
import os
from pathlib import Path
import threading
import time


class MaintenanceHistoryStore:
    def __init__(self, path=None, maximum_events=1000):
        self.path = Path(path) if path is not None else Path(__file__).resolve().parents[2] / "data" / "maintenance_history.jsonl"
        self.maximum_events = maximum_events
        self._lock = threading.RLock()

    def append(self, owner_id, event):
        if not isinstance(owner_id, str) or not owner_id:
            raise ValueError("An owner identity is required.")
        if not isinstance(event, dict):
            raise ValueError("A maintenance event is required.")
        safe = {
            "timestamp": time.time(),
            "owner_id": owner_id,
            "proposal_id": str(event.get("proposal_id", ""))[:64],
            "proposal_digest": str(event.get("proposal_digest", ""))[:64],
            "risk_level": str(event.get("risk_level", ""))[:16],
            "status": str(event.get("status", ""))[:40],
            "backup_id": str(event.get("backup_id", ""))[:128],
            "affected_files": [str(item)[:240] for item in event.get("affected_files", [])[:20]],
            "detail": str(event.get("detail", ""))[:500],
        }
        encoded = json.dumps(safe, sort_keys=True, separators=(",", ":")) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            existing = []
            if self.path.exists():
                existing = self.path.read_text("utf-8").splitlines()[-self.maximum_events + 1:]
            temp = self.path.with_name(self.path.name + ".tmp")
            with temp.open("w", encoding="utf-8") as handle:
                handle.write("\n".join(existing) + ("\n" if existing else ""))
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)

    def list_for_owner(self, owner_id, limit=100):
        if not isinstance(owner_id, str) or not owner_id:
            raise ValueError("An owner identity is required.")
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("History limit must be between 1 and 200.")
        with self._lock:
            if not self.path.exists():
                return []
            lines = self.path.read_text("utf-8").splitlines()[-self.maximum_events:]
        events = []
        for line in lines:
            try:
                item = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(item, dict) and item.get("owner_id") == owner_id:
                item.pop("owner_id", None)
                events.append(item)
        return events[-limit:][::-1]
