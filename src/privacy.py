from dataclasses import dataclass
import json

from .knowledge import copy_keys, member_copy_keys
from .learning import candidate_record_id
from .policy import lesson_key
from .store import WaystoneError, fingerprint, identifier, iso_time


@dataclass(frozen=True)
class LessonVersion:
    ids: frozenset
    copies: frozenset


def versions(record):
    if record.metadata["tier"] == "monthly":
        for member in record.metadata["members"]:
            ids = frozenset([member["id"], *member["record_ids"]])
            yield LessonVersion(ids, frozenset(member_copy_keys(member)))
        return
    ids = frozenset([record.id, *record.metadata.get("record_ids", [])])
    copies = record.copy_ids
    if record.metadata.get("group") == "changes" and not record.metadata.get("copy_ids"):
        # Earlier snapshots stored the old body before the first status line.
        previous = record.body.split("\n\nPrevious status:", 1)[0]
        copies |= copy_keys(record.title, previous, record.metadata["sources"])
    yield LessonVersion(ids, frozenset(copies))


class Forget:
    def __init__(self, store, knowledge, history, learning):
        self.store = store
        self.knowledge = knowledge
        self.history = history
        self.learning = learning

    def apply(self, record_id):
        record_id = identifier(record_id, "record ID")
        records = self.knowledge.all_records(include_revoked=True)
        revocations = self.knowledge.revocations()
        marker = self.marker(record_id, records)
        already_forgotten = any(record_id == row.get("request_id") or record_id in row["record_ids"]
                                for row in revocations)
        if marker is not None and not any(
            row.get("request_id") == record_id and row["record_ids"] == marker["record_ids"]
            and row.get("copy_ids") == marker["copy_ids"] for row in revocations
        ):
            revocations.append(marker)
            path = self.store.path("store/state", "revocations.jsonl")
            self.store.write(path, "".join(json.dumps(row, sort_keys=True) + "\n" for row in revocations))
        if not (marker or already_forgotten):
            raise WaystoneError("No readable record or historical event with that ID")
        self.purge()
        self.knowledge.restore_index()
        outcome = {"status": "forgotten", "record_id": record_id}
        if self.store.issues:
            return {**outcome, "status": "cleanup_incomplete", "recall_revoked": True, "issues": self.store.issues}
        return outcome

    def marker(self, record_id, records):
        ids = {record_id}
        all_versions = []
        for record in records.values():
            try:
                entries = list(versions(record))
            except (WaystoneError, ValueError, TypeError, KeyError) as error:
                self.store.report(record.path, error)
                continue
            if record.id == record_id and record.metadata["tier"] == "monthly":
                # A month can later acquire new members. Revoke its members, not the month ID.
                ids.discard(record_id)
                ids.update(item for version in entries for item in version.ids)
            all_versions.extend(entries)
        if not any(version.ids.intersection(ids) for version in all_versions):
            return None
        provenance = self.knowledge.provenance()
        copies = set()
        while True:
            previous = len(ids), len(copies)
            for related in ids:
                info = provenance.get(related, {})
                if isinstance(info, dict):
                    copies.update(info.get("copy_ids", []))
            for record in records.values():
                if record.id in ids and record.metadata["tier"] != "monthly":
                    info = provenance.get(record.id, {})
                    legacy = info if isinstance(info, list) else info.get("legacy_source_ids", [])
                    copies.update(fingerprint([record.title, record.body, source_id]) for source_id in legacy)
            for version in all_versions:
                if ids.intersection(version.ids) or copies.intersection(version.copies):
                    ids.update(version.ids)
                    copies.update(version.copies)
            if previous == (len(ids), len(copies)):
                break
        lessons = {lesson_key({"lesson": record.body}) for record in records.values() if record.id in ids}
        for record in records.values():
            if record.id in ids or ids.intersection(record.metadata.get("record_ids", [])):
                lessons.update(record.metadata.get("lesson_ids", []))
                for member in record.metadata.get("members", []):
                    if member["id"] in ids:
                        lessons.update(member.get("lesson_ids", []))
        for candidate in self.learning.candidates():
            if candidate_record_id(candidate) in ids:
                copies.update(copy_keys(candidate["title"], candidate["lesson"], candidate["sources"]))
        return {"request_id": record_id, "lesson_ids": sorted(lessons), "record_ids": sorted(ids), "copy_ids": sorted(copies),
                "source_ids": [], "forgotten_at": iso_time()}

    def purge(self):
        marks = self.knowledge.revocations()
        if not marks:
            return
        for record in self.knowledge.all_records(include_revoked=True).values():
            try:
                visible = self.knowledge.visible(record, marks)
                if visible is None:
                    self.store.remove(record.path)
                elif visible != record:
                    self.knowledge.put(visible)
            except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
                self.store.report(record.path, error)
        for candidate in self.learning.candidates():
            if self.learning.candidate_revoked(candidate, marks):
                try:
                    self.learning.finish(candidate, "revoked")
                except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
                    self.store.report(self.learning.queue_path(candidate["event_id"]), error)
        self.scrub_staging(marks)
        ids = {key for mark in marks for key in mark["record_ids"]}
        outcomes = self.learning.outcomes()
        for event, outcome in outcomes.items():
            if outcome.get("record_id") in ids or outcome["status"] == "revoked":
                outcomes[event] = {"event_id": event, "status": "revoked", "reason": "revoked",
                                   "scope": None, "disposition": "revoked"}
                self.learning.ops.clear_failure(event)
        self.store.write_json(self.learning.outcomes_path, outcomes)
        provenance = self.knowledge.provenance()
        if ids.intersection(provenance):
            self.store.write_json(self.knowledge.provenance_path(), {
                key: value for key, value in provenance.items() if key not in ids
            })
        self.history.groups()
        self.knowledge.route()

    def scrub_staging(self, marks):
        manifest_path = self.store.path("workspace/imports", "manifest.json")
        for path in self.store.files("workspace/imports", "*.json", tolerate_errors=True):
            if path == manifest_path:
                continue
            try:
                self.scrub_payload(path, marks)
            except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
                self.store.report(path, error)
        try:
            self.scrub_manifest(manifest_path, marks)
        except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
            self.store.report(manifest_path, error)

    def scrub_payload(self, path, marks):
        payload = self.store.json(path)
        if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
            raise WaystoneError("Unreadable memory payload")
        remaining = []
        for entry in payload["entries"]:
            try:
                if isinstance(entry, dict) and self.knowledge.revoked([entry.get("record_id")], [], marks):
                    continue
                fields = self.learning.candidate_fields(entry)
                copies = copy_keys(fields["title"], fields["lesson"], fields["sources"])
                if self.knowledge.revoked([fields.get("record_id")], fields["sources"], marks, copies=copies):
                    continue
            except (WaystoneError, ValueError, TypeError, KeyError) as error:
                self.store.report(path, error)
            remaining.append(entry)
        if len(remaining) != len(payload["entries"]):
            self.store.write_json(path, {**payload, "entries": remaining})

    def scrub_manifest(self, path, marks):
        manifest = self.store.json(path, default={})
        outcomes = self.learning.outcomes()
        ids = {item for mark in marks for item in mark["record_ids"]}
        copy_ids = {item for mark in marks for item in mark.get("copy_ids", [])}
        legacy_sources = {item for mark in marks for item in mark["source_ids"]}
        for row in manifest.values():
            if (
                copy_ids.intersection(row.get("copy_ids", []))
                or legacy_sources.intersection(row.get("source_ids", []))
                or outcomes.get(row.get("event_id"), {}).get("record_id") in ids
            ):
                row["disposition"] = "revoked"
        if manifest:
            self.store.write_json(path, manifest)
