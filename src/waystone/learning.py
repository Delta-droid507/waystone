from datetime import datetime, timedelta
from pathlib import Path
import sqlite3

from .history import History
from .knowledge import STATUSES, Record, copy_keys, record_directory, sources
from .scope import Resolution, validate_scope
from .store import WaystoneError, fingerprint, identifier, iso_date, iso_time, now, text_field


REVIEW_WINDOW = timedelta(days=30)
REVISION_FIELDS = ("title", "lesson", "sources", "kind", "record_id", "story_id", "task_id", "time_sensitive",
                   "group", "new_status", "scope", "scope_evidence", "target_revision")


def revision_for(candidate):
    return fingerprint({key: candidate[key] for key in REVISION_FIELDS if key in candidate})


def candidate_record_id(candidate):
    return candidate.get("record_id") or "m-" + candidate["event_id"][2:]


class Learning:
    def __init__(self, store, knowledge, catalog, work):
        self.store = store
        self.knowledge = knowledge
        self.catalog = catalog
        self.work = work
        self.history = History(store, knowledge)

    def queue_path(self, event_id):
        return self.store.path("store/queue", f"{identifier(event_id, 'event ID')}.json")

    @property
    def outcomes_path(self):
        return self.store.path("store/state", "outcomes.json")

    def outcomes(self):
        return self.store.json(self.outcomes_path, default={})

    def candidates(self):
        candidates = []
        for path in self.store.files("store/queue", "*.json", tolerate_errors=True):
            try:
                candidate = self.store.json(path)
                self.candidate_fields(candidate)
                if path != self.queue_path(candidate["event_id"]):
                    raise WaystoneError("Candidate ID does not match its filename")
                validate_scope(candidate["scope"])
                for key in ("queued_at", "review_until"):
                    if datetime.fromisoformat(candidate[key]).tzinfo is None:
                        raise WaystoneError("Candidate date must have a time zone")
                if candidate["status"] not in {"pending", "approved_pending_publication"} or not candidate["revision"]:
                    raise WaystoneError("Candidate decision is invalid")
                candidates.append(candidate)
            except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
                self.store.report(path, error)
        return candidates

    def candidate_fields(self, value):
        if not isinstance(value, dict):
            raise WaystoneError("A learning candidate must be an object")
        fields = {
            "title": text_field(value.get("title"), "Candidate title", single_line=True),
            "lesson": text_field(value.get("lesson"), "Proposed lesson"),
            "sources": sources(value.get("sources")),
            "kind": identifier(value.get("kind", "lesson"), "candidate kind"),
        }
        for key in ("record_id", "story_id", "task_id", "group"):
            if key in value:
                fields[key] = identifier(value[key], key)
        if "time_sensitive" in value:
            if not isinstance(value["time_sensitive"], bool):
                raise WaystoneError("time_sensitive must be a boolean")
            fields["time_sensitive"] = value["time_sensitive"]
        if "new_status" in value:
            if value["new_status"] not in STATUSES or "record_id" not in fields:
                raise WaystoneError("A status change needs an existing record and a valid new status")
            fields["new_status"] = value["new_status"]
        return fields

    def resolve(self, value, fields, confirmed=None):
        context = value.get("context", {})
        if not isinstance(context, dict):
            raise WaystoneError("Candidate context must be a JSON object")
        context = dict(context)
        context.setdefault("request", f"{fields['title']}\n{fields['lesson']}")
        context.pop("confirmed_project_id", None)
        context.update({key: fields[key] for key in ("story_id", "task_id") if key in fields})
        context = self.work.context(context)
        return self.catalog.resolve(context, proposed=value.get("scope"), confirmed=confirmed)

    def capture(self, value, *, confirmed=None, captured_at=None, resolution=None):
        fields = self.candidate_fields(value)
        resolution = resolution or self.resolve(value, fields, confirmed)
        if resolution.scope is None:
            return resolution.question()
        fields.update(scope=resolution.scope, scope_evidence=list(resolution.evidence))
        target_id = fields.get("record_id")
        copies = copy_keys(fields["title"], fields["lesson"], fields["sources"])
        if self.knowledge.revoked([target_id] if target_id else [], fields["sources"], copies=copies):
            return {"status": "revoked"}
        if target_id:
            self.finish_earlier_publication(target_id)
        records = self.knowledge.all_records()
        if target_id:
            target = records.get(target_id)
            if target is None or target.metadata["scope"] != resolution.scope or target.metadata["tier"] != "current":
                raise WaystoneError("The record to change must be a current topic in the resolved scope")
            fields["target_revision"] = target.revision
        event_id = "e-" + fingerprint([
            fields["scope"], fields["kind"], fields["title"], fields["lesson"],
            sorted(fields["sources"]), target_id, fields.get("new_status"), fields.get("time_sensitive", False),
        ])[:32]
        record_id = target_id or "m-" + event_id[2:]
        if self.knowledge.revoked([record_id], fields["sources"], copies=copies):
            return {"status": "revoked"}
        duplicate = self.find_duplicate(event_id, fields, records)
        if duplicate:
            owner_event, owner_record = duplicate
            if owner_record:
                self.knowledge.add_provenance(owner_record, copies)
            return {"status": "duplicate", "event_id": owner_event, "scope": fields["scope"]}
        candidate = {**fields, "event_id": event_id, "captured_at": captured_at or now().date().isoformat(),
                     "queued_at": iso_time(), "review_until": (now() + REVIEW_WINDOW).isoformat(),
                     "status": "pending", "revision": revision_for(fields)}
        self.store.write_json(self.queue_path(event_id), candidate)
        return {"status": "pending", "event_id": event_id, "scope": fields["scope"]}

    def find_duplicate(self, event_id, fields, records):
        stored = self.outcomes().get(event_id)
        if stored:
            return event_id, stored.get("record_id")
        kind = fields["kind"]
        content = (fields["scope"], fields["title"], fields["lesson"], kind, fields.get("time_sensitive", False))
        for row in self.reviewable():
            if row["event_id"] == event_id or (
                (row["scope"], row["title"], row["lesson"], row["kind"], row.get("time_sensitive", False)) == content
                and row.get("new_status", "current") == fields.get("new_status", "current")
                and row.get("record_id") == fields.get("record_id")
            ):
                return row["event_id"], candidate_record_id(row)
        target_id = fields.get("record_id")
        tier = "recent" if kind == "after_action" and not target_id else "current"
        for record in records.values():
            if (
                record.metadata["tier"] == tier
                and record.metadata["status"] == fields.get("new_status", "current")
                and (not target_id or record.id == target_id)
                and (record.metadata["scope"], record.title, record.body, record.metadata.get("kind"),
                     record.metadata.get("time_sensitive", False)) == content
            ):
                return record.metadata["event_id"], record.id
        return None

    def import_payload(self, path, confirmations):
        supplied = Path(path)
        staged = self.store.path(supplied if supplied.is_absolute() else self.store.root / supplied)
        if not staged.is_relative_to(self.store.path("workspace/imports")) or staged.suffix != ".json":
            raise WaystoneError("Payload must be a JSON file inside workspace/imports/")
        if staged.name == "manifest.json":
            raise WaystoneError("Select a payload file rather than the import manifest")
        payload = self.read_payload(staged)
        entries = payload["entries"]
        ids = [identifier(entry.get("id"), "payload entry ID") for entry in entries]
        if len(set(ids)) != len(ids):
            raise WaystoneError("Payload contains duplicate entry IDs")
        if set(confirmations) - set(ids):
            raise WaystoneError("Confirmation refers to an unknown payload entry")
        if set(confirmations.values()) - set(self.catalog.projects):
            raise WaystoneError("Confirmed project is not in projects.toml")
        manifest_path = self.store.path("workspace/imports", "manifest.json")
        manifest = self.store.json(manifest_path, default={})
        receipts_path = self.store.path("store/state", "import-receipts.json")
        receipts = self.store.json(receipts_path, default={})
        old_receipts = {row["fingerprint"]: row for row in manifest.values() if row.get("scope")}
        outcomes = []
        filename = str(staged.relative_to(self.store.root))
        for entry in entries:
            entry_fingerprint = fingerprint(entry)
            manifest_key = fingerprint([filename, entry["id"], entry_fingerprint])
            previous = receipts.get(entry_fingerprint) or old_receipts.get(entry_fingerprint, {})
            selected = confirmations.get(entry["id"])
            outcome, binding = self.import_entry(entry, selected, previous, payload["captured_at"],
                                                 receipts, receipts_path, entry_fingerprint)
            manifest[manifest_key] = {
                "file": filename, "entry_id": entry["id"],
                "captured_at": payload["captured_at"], "fingerprint": entry_fingerprint,
                "source_ids": [fingerprint(source) for source in sources(entry["sources"])],
                "copy_ids": sorted(copy_keys(entry["title"], entry["lesson"], entry["sources"])),
                "scope": binding.get("scope"), "disposition": outcome["status"],
                "event_id": outcome.get("event_id"), "confirmed_project_id": binding.get("confirmed_project_id"),
            }
            outcomes.append({"entry_id": entry["id"], **outcome})
            self.store.write_json(manifest_path, manifest)
        return {"entries": outcomes}

    def import_entry(self, entry, selected, previous, captured_at, receipts, receipts_path, key):
        fields = self.candidate_fields(entry)
        copies = copy_keys(fields["title"], fields["lesson"], fields["sources"])
        event = previous.get("event_id")
        record = self.outcomes().get(event, {}).get("record_id") if event else None
        if self.knowledge.revoked([fields.get("record_id"), record], fields["sources"], copies=copies):
            return {"status": "revoked"}, previous
        scope = previous.get("scope")
        if scope and selected and scope != f"projects/{selected}":
            raise WaystoneError("This entry already has a project. Use rescope on the published record")
        if scope and previous.get("disposition") in {"pending", "duplicate"}:
            receipts[key] = previous
            self.store.write_json(receipts_path, receipts)
            return {"status": "duplicate", "event_id": event, "scope": scope}, previous
        resolution = (Resolution(validate_scope(scope), tuple(previous.get("scope_evidence", ())))
                      if scope else self.resolve(entry, fields, selected))
        if resolution.scope is None:
            return resolution.question(), {}
        binding = {
            "scope": resolution.scope, "scope_evidence": list(resolution.evidence),
            "confirmed_project_id": selected or previous.get("confirmed_project_id"), "disposition": "assigned",
        }
        receipts[key] = binding
        self.store.write_json(receipts_path, receipts)
        outcome = self.capture(entry, captured_at=captured_at, resolution=resolution)
        binding = {**binding, "disposition": outcome["status"], "event_id": outcome.get("event_id")}
        receipts[key] = binding
        self.store.write_json(receipts_path, receipts)
        return outcome, binding

    def read_payload(self, staged):
        payload = self.store.json(staged)
        if not isinstance(payload, dict) or type(payload.get("version")) is not int or payload["version"] != 1:
            raise WaystoneError("Expected a version 1 memory payload")
        iso_date(payload.get("captured_at"))
        if not isinstance(payload.get("entries"), list):
            raise WaystoneError("Payload entries must be an array")
        for entry in payload["entries"]:
            self.candidate_fields(entry)
        return payload

    def expire(self):
        for candidate in self.reviewable():
            if candidate["status"] == "pending" and datetime.fromisoformat(candidate["review_until"]) <= now():
                self.finish(candidate, "expired")

    def review_list(self):
        self.expire()
        return [
            {**{key: row[key] for key in ("event_id", "title", "scope", "status", "review_until")},
             "age_days": (now() - datetime.fromisoformat(row["queued_at"])).days}
            for row in self.reviewable()
        ]

    def reviewable(self):
        outcomes = self.outcomes()
        marks = self.knowledge.revocations()
        return [candidate for candidate in self.candidates() if candidate["event_id"] not in outcomes
                and not self.candidate_revoked(candidate, marks)]

    def candidate_revoked(self, candidate, marks=None):
        return self.knowledge.revoked(
            [candidate_record_id(candidate)], candidate["sources"], marks,
            copies=copy_keys(candidate["title"], candidate["lesson"], candidate["sources"]),
        )

    def review_show(self, event_id):
        self.expire()
        self.queue_path(event_id)
        candidate = next((item for item in self.reviewable() if item["event_id"] == event_id), None)
        if candidate is None:
            raise WaystoneError("No candidate with that ID")
        target = self.knowledge.all_records().get(candidate.get("record_id"))
        if candidate["status"] == "pending" and candidate["revision"] != revision_for(candidate):
            self.return_for_review(candidate, target)
        return {**candidate, "would_change": target.response(self.store.root) if target else None}

    def renew(self, event_id):
        candidate = self.review_show(event_id)
        if candidate["status"] != "pending":
            raise WaystoneError("Only undecided proposals can be renewed")
        candidate.pop("would_change")
        candidate["review_until"] = (now() + REVIEW_WINDOW).isoformat()
        self.store.write_json(self.queue_path(event_id), candidate)
        return {"status": "pending", "event_id": event_id, "review_until": candidate["review_until"]}

    def reject(self, event_id):
        candidate = self.review_show(event_id)
        if candidate["status"] != "pending":
            raise WaystoneError("Only undecided proposals can be rejected")
        return self.finish(candidate, "rejected")

    def approve(self, event_id, revision):
        existing = self.outcomes().get(event_id)
        if existing and existing["status"] == "published" and existing.get("revision") == revision:
            if self.knowledge.revoked([existing["record_id"]], []):
                return {"status": "revoked", "event_id": event_id}
            return existing
        candidate = self.review_show(event_id)
        if candidate.get("record_id"):
            self.finish_earlier_publication(candidate["record_id"], exclude=event_id)
        if candidate["revision"] != revision:
            raise WaystoneError("Candidate revision changed. Review it again before approving")
        candidate.pop("would_change")
        candidate.update(status="approved_pending_publication", approved_revision=revision)
        self.store.write_json(self.queue_path(event_id), candidate)
        return self.publish(candidate)

    def finish_earlier_publication(self, record_id, *, exclude=None):
        for candidate in self.reviewable():
            if (candidate_record_id(candidate) != record_id or candidate["event_id"] == exclude
                    or candidate["status"] != "approved_pending_publication"):
                continue
            result = self.publish(candidate)
            if result["status"] == "needs_review":
                raise WaystoneError("An interrupted correction needs review before another correction")

    def publish(self, candidate):
        failures = self.store.path("store/state", "processing-failures.json")
        event_id = candidate["event_id"]
        rows = self.store.json(failures, default={})
        try:
            outcome = self._publish(candidate)
        except (OSError, sqlite3.Error, ValueError, WaystoneError) as error:
            rows[event_id] = {"attempts": rows.get(event_id, {}).get("attempts", 0) + 1,
                              "last_failure": iso_time(), "error": type(error).__name__}
            self.store.write_json(failures, rows)
            raise
        if event_id in rows:
            rows.pop(event_id)
            self.store.write_json(failures, rows)
        return outcome

    def _publish(self, candidate):
        event_id = candidate["event_id"]
        target_id = candidate.get("record_id")
        record_id = candidate_record_id(candidate)
        previous = self.knowledge.all_records().get(record_id)
        if self.candidate_revoked(candidate):
            return self.finish(candidate, "revoked")
        if target_id and (previous is None or previous.metadata["scope"] != candidate["scope"]):
            return self.finish(candidate, "invalidated")
        already_written = previous and previous.metadata.get("event_id") == event_id
        if not already_written and target_id and (previous is None or previous.revision != candidate.get("target_revision")):
            return self.return_for_review(candidate, previous)
        if candidate.get("approved_revision") != revision_for(candidate):
            return self.return_for_review(candidate, previous)
        if not already_written:
            if previous is not None:
                self.knowledge.add_provenance(record_id, previous.copy_ids)
                self.history.snapshot(previous, candidate)
            self.knowledge.add_provenance(record_id, copy_keys(
                candidate["title"], candidate["lesson"], candidate["sources"]
            ))
            self.knowledge.put(self.topic_record(candidate, record_id))
        if previous is not None and target_id:
            self.nominate_transition(candidate)
        self.history.groups()
        self.knowledge.route()
        self.knowledge.restore_index()
        return self.finish(candidate, "published", record_id)

    def topic_record(self, candidate, record_id):
        meta = {key: candidate[key] for key in ("scope", "sources", "event_id", "kind", "scope_evidence",
                                               "story_id", "task_id", "group", "time_sensitive") if key in candidate}
        tier = "recent" if candidate["kind"] == "after_action" and not candidate.get("record_id") else "current"
        meta.update(id=record_id, status=candidate.get("new_status", "current"), tier=tier,
                    confirmed_on=now().date().isoformat())
        path = record_directory(self.store, candidate["scope"], tier) / f"{record_id}.md"
        return Record(meta, candidate["title"], candidate["lesson"], path)

    def nominate_transition(self, candidate):
        project = candidate["scope"].removeprefix("projects/")
        self.capture({
            "title": f"Follow-up on {candidate['title']}",
            "lesson": candidate["lesson"],
            "kind": "transition",
            "scope": candidate["scope"],
            "sources": candidate["sources"],
        }, confirmed=project if candidate["scope"].startswith("projects/") else None)

    def return_for_review(self, candidate, current):
        if candidate.get("record_id") and current is None:
            return self.finish(candidate, "invalidated")
        candidate.pop("approved_revision", None)
        candidate["target_revision"] = current.revision if current else None
        candidate["revision"] = revision_for(candidate)
        candidate["status"] = "pending"
        candidate["review_until"] = (now() + REVIEW_WINDOW).isoformat()
        self.store.write_json(self.queue_path(candidate["event_id"]), candidate)
        return {"status": "needs_review", "event_id": candidate["event_id"], "revision": candidate["revision"]}

    def finish(self, candidate, status, record_id=None):
        event_id = candidate["event_id"]
        outcomes = self.outcomes()
        if event_id in outcomes:
            self.store.remove(self.queue_path(event_id))
            return outcomes[event_id]
        outcome = {"status": status, "event_id": event_id, "revision": candidate["revision"]}
        if record_id is not None:
            outcome["record_id"] = record_id
        outcomes[event_id] = outcome
        self.store.write_json(self.outcomes_path, outcomes)
        self.store.remove(self.queue_path(event_id))
        return outcome

    def process(self):
        self.expire()
        outcomes = []
        for candidate in self.candidates():
            existing = self.outcomes().get(candidate["event_id"])
            if existing:
                self.store.remove(self.queue_path(candidate["event_id"]))
                outcomes.append(existing)
            elif candidate["status"] == "approved_pending_publication":
                try:
                    outcomes.append(self.publish(candidate))
                except (OSError, sqlite3.Error, ValueError, WaystoneError) as error:
                    self.store.report(self.queue_path(candidate["event_id"]), error)
                    outcomes.append({"status": "publication_failed", "event_id": candidate["event_id"]})
        return {"processed": outcomes}

    def status(self):
        pending = self.review_list()
        return {
            "queued": len(pending),
            "awaiting_review": sum(row["status"] == "pending" for row in pending),
            "pending_publications": sum(row["status"] == "approved_pending_publication" for row in pending),
            "expired": sum(row["status"] == "expired" for row in self.outcomes().values()),
            "processing_failures": self.store.json(self.store.path("store/state", "processing-failures.json"), default={}),
            "index": self.knowledge.index_state(),
        }
