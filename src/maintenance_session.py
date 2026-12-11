"""Short-lived in-memory sessions for the System Maintenance workshop."""
import hashlib
import secrets
import threading
import time


class MaintenanceSessionStore:
    """Issue opaque workshop tokens that expire after ten minutes of inactivity."""

    IDLE_TIMEOUT_SECONDS = 600

    def __init__(self, idle_timeout_seconds=IDLE_TIMEOUT_SECONDS, clock=None):
        if type(idle_timeout_seconds) is not int or not 60 <= idle_timeout_seconds <= 3600:
            raise ValueError("Maintenance idle timeout must be between 60 and 3600 seconds.")
        self.idle_timeout_seconds = idle_timeout_seconds
        self._clock = clock or time.monotonic
        self._sessions = {}
        self._lock = threading.RLock()

    @staticmethod
    def _digest(token):
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def issue(self, owner_id):
        if not isinstance(owner_id, str) or not owner_id or len(owner_id) > 128:
            raise ValueError("A valid owner identity is required.")
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[self._digest(token)] = {
                "owner_id": owner_id,
                "last_activity": self._clock(),
            }
        return {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": self.idle_timeout_seconds,
        }

    def verify(self, token):
        if not isinstance(token, str) or not token or len(token) > 256:
            return None
        digest = self._digest(token)
        with self._lock:
            session = self._sessions.get(digest)
            if not isinstance(session, dict):
                return None
            now = self._clock()
            last_activity = session.get("last_activity")
            owner_id = session.get("owner_id")
            if (
                not isinstance(last_activity, (int, float))
                or not isinstance(owner_id, str)
                or now - last_activity >= self.idle_timeout_seconds
            ):
                self._sessions.pop(digest, None)
                return None
            session["last_activity"] = now
            return {"id": owner_id}

    def revoke(self, token):
        if not isinstance(token, str) or not token or len(token) > 256:
            return False
        with self._lock:
            return self._sessions.pop(self._digest(token), None) is not None
