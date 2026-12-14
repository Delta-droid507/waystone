from datetime import date, timedelta
from itertools import groupby

from .knowledge import Record, copy_keys, monthly_record, read_record, record_directory
from .policy import lesson_key
from .store import WaystoneError, fingerprint, identifier, now


class History:
    def __init__(self, store, knowledge):
        self.store = store
        self.knowledge = knowledge

    def snapshot(self, previous, candidate):
        event_id = "h-" + fingerprint([previous.id, candidate["event_id"]])[:32]
        scope = previous.metadata["scope"]
        path = record_directory(self.store, scope, "recent") / f"{event_id}.md"
        if path.exists():
            return event_id
        new_status = candidate.get("new_status", "current")
        references = list(dict.fromkeys([*previous.metadata["sources"], *candidate["sources"]]))
        metadata = {
            "id": event_id, "scope": scope, "confirmed_on": now().date().isoformat(),
            "status": "superseded" if new_status == "current" else new_status, "tier": "recent",
            "lesson_ids": [lesson_key({"lesson": previous.body}), lesson_key(candidate)],
            "record_ids": [previous.id], "sources": references, "group": "changes",
            "event_id": candidate["event_id"],
            "time_sensitive": previous.metadata.get("time_sensitive", False) or candidate.get("time_sensitive", False),
            "copy_ids": sorted(previous.copy_ids | copy_keys(
                candidate["title"], candidate["lesson"], candidate["sources"]
            )),
        }
        body = (
            f"{previous.body}\n\n"
            f"Previous status: {previous.metadata['status']}\n\n"
            f"New status: {new_status}\n\n"
            f"Change: {candidate['lesson']}\n\n"
            f"New evidence: {', '.join(candidate['sources'])}"
        )
        self.knowledge.put(Record(metadata, previous.title, body, path))
        return event_id

    @staticmethod
    def member(record):
        body = " ".join(record.body.split())
        return {
            "id": record.id, "record_ids": record.metadata.get("record_ids", []),
            "date": record.metadata["confirmed_on"], "status": record.metadata["status"],
            "title": record.title, "sources": record.metadata["sources"],
            "group": record.metadata.get("group", "reviews"),
            "time_sensitive": record.metadata.get("time_sensitive", False),
            "copy_ids": sorted(record.copy_ids),
            "lesson_ids": record.metadata.get("lesson_ids", [lesson_key({"lesson": record.body})]),
            "summary": body if len(body) <= 320 else body[:317].rstrip() + "…",
        }

    @staticmethod
    def month_key(record):
        return record.metadata["scope"], record.metadata["confirmed_on"][:7]

    def compact(self):
        records = self.knowledge.all_records()
        cutoff = now().date() - timedelta(days=30)
        revocations = self.knowledge.revocations()
        compacted = 0
        expired = sorted((record for record in records.values() if record.metadata["tier"] == "recent"
                          and date.fromisoformat(record.metadata["confirmed_on"]) < cutoff), key=self.month_key)
        for (scope, month), group in groupby(expired, key=self.month_key):
            events = list(group)
            summary_id = "h-" + fingerprint(["month", month, scope])[:32]
            path = record_directory(self.store, scope, "monthly") / f"{month}.md"
            try:
                previous = read_record(self.store, path, "monthly") if path.exists() else None
                if previous is not None:
                    if previous.id != summary_id:
                        raise WaystoneError("Existing monthly summary has a different ID")
                    previous = self.knowledge.visible(previous, revocations)
            except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
                self.store.report(path, error)
                continue
            members = {member["id"]: member for member in previous.metadata.get("members", [])} if previous else {}
            members.update({record.id: self.member(record) for record in events})
            self.knowledge.put(monthly_record(path, summary_id, scope, list(members.values())))
            for event in events:
                self.store.remove(event.path)
            compacted += len(events)
        self.groups()
        return compacted

    def groups(self):
        expected = set()
        groups = {}
        for record in self.knowledge.all_records().values():
            if record.metadata["tier"] == "current":
                continue
            members = record.metadata.get("members", []) if record.metadata["tier"] == "monthly" else [self.member(record)]
            for member in members:
                key = record.metadata["scope"], member["group"]
                groups.setdefault(key, {})[member["id"]] = member
        for (scope, name), members in sorted(groups.items()):
            path = self.store.path("store/knowledge/history/groups", scope, f"{identifier(name, 'history group')}.md")
            expected.add(path)
            links = [f"- **Read when** {item['title']} applies. Record `{item['id']}`."
                     for item in sorted(members.values(), key=lambda item: (item["date"], item["id"]))]
            self.store.write(path, f"# {name.title()}\n\n" + "\n".join(links) + "\n")
        for path in self.store.files("store/knowledge/history/groups", "*.md", tolerate_errors=True):
            if path not in expected and path.name != "README.template.md":
                self.store.remove(path)
