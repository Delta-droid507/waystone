"""Small operational records. No source material or exception messages in worker state."""
from datetime import datetime, timedelta
import sqlite3

from .store import WaystoneError, iso_time, now

FAILURES = (OSError, sqlite3.Error, ValueError, WaystoneError, TypeError, KeyError)
RETRIES = (1, 5, 15)


class Operations:
    def __init__(self, store):
        self.store = store
        self.path = store.path("store/state", "publication.json")

    def read(self):
        return self.store.json(self.path, default={"mode": "review-only", "paused": False})

    def update(self, **fields):
        state = self.read()
        state.update(fields)
        self.store.write_json(self.path, state)
        return state

    def mode(self, mode):
        fields = {"mode": mode}
        if mode == "automatic" and self.read()["mode"] != "automatic":
            fields["cutover"] = now().isoformat()
        self.update(**fields)
        return fields

    def notice(self, name):
        notices = self.read().get("notices", [])
        if name not in notices:
            self.update(notices=[*notices, name])

    def count(self, group, reason):
        counts = self.read().get(group, {})
        counts[reason] = counts.get(reason, 0) + 1
        self.update(**{group: counts})

    @property
    def failures_path(self):
        return self.store.path("store/state", "processing-failures.json")

    def failures(self):
        return self.store.json(self.failures_path, default={})

    def fail_event(self, event_id, error):
        rows = self.failures()
        attempts = rows.get(event_id, {}).get("attempts", 0) + 1
        row = {"attempts": attempts, "last_failure": iso_time(), "error": type(error).__name__}
        if attempts <= len(RETRIES):
            row["retry_at"] = (now() + timedelta(minutes=RETRIES[attempts - 1])).isoformat()
        else:
            row["isolated"] = True
            self.notice("isolated:" + event_id)
        rows[event_id] = row
        self.store.write_json(self.failures_path, rows)
        self.count("failure_reasons", row["error"])

    def clear_failure(self, event_id):
        rows = self.failures()
        if rows.pop(event_id, None):
            self.store.write_json(self.failures_path, rows)

    @staticmethod
    def due(failure, worker):
        if not worker or not failure:
            return True
        return not failure.get("isolated") and datetime.fromisoformat(failure["retry_at"]) <= now()

    def failed_drain(self, error):
        state = self.read()
        count = state.get("consecutive_failures", 0) + 1
        if count == 3:
            self.notice("promotion_paused")
        self.count("failure_reasons", type(error).__name__)
        self.update(consecutive_failures=count, paused=count >= 3)

    def healthy(self):
        if self.read().get("paused"):
            self.notice("promotion_resumed")
        self.update(paused=False, consecutive_failures=0)
