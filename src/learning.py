from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from . import policy
from .checkpoints import capture_status
from .operations import FAILURES, Operations

from .history import History
from .knowledge import STATUSES, Record, copy_keys, record_directory, sources
from .scope import Resolution, validate_scope
from .signals import Signals, verify_scope
from .store import WaystoneError, fingerprint, identifier, iso_date, iso_time, now, text_field


UNDECIDED = {"pending", "unresolved"}
DECIDED = {"approved_pending_publication", "auto_pending_publication"}


def receipt(row, status, reason):
    return {"event_id": row["event_id"], "scope": row.get("scope"), "status": status,
            "disposition": status, "reason": reason}


REVIEW_WINDOW = timedelta(days=30)
REVISION_FIELDS = ("title", "lesson", "sources", "kind", "record_id", "story_id", "task_id", "time_sensitive",
                   "group", "new_status", "scope", "scope_evidence", "target_revision", "evidence_type",
                   "origin", "quality", "files", "evidence_fingerprint", "eligible", "observed_at", "cutover",
                   "follow_up", "transition_record", "scope_paths")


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
        self.ops = Operations(store)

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
                if candidate["scope"] is not None or candidate["status"] not in {"queued", "unresolved"}:
                    validate_scope(candidate["scope"])
                for key in ("queued_at", "review_until"):
                    if datetime.fromisoformat(candidate[key]).tzinfo is None:
                        raise WaystoneError("Candidate date must have a time zone")
                if candidate["status"] not in UNDECIDED | DECIDED | {"queued"} or not candidate["revision"]:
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
        if "follow_up" in value and "new_status" in value:
            fields["follow_up"] = text_field(value["follow_up"], "Follow-up", single_line=True)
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

    def live_scope(self, value, fields, proof, confirmed=None):
        context = dict(value.get("context", {}))
        for key in ("story_id", "task_id"):
            if key in context:
                if context[key] != fields.setdefault(key, identifier(context[key], key)):
                    raise WaystoneError("Inconsistent work IDs")
            if key in fields:
                context[key] = fields[key]
        context.pop("confirmed_project_id", None)
        context = self.work.context(context)
        context.setdefault("request", fields["title"] + "\n" + fields["lesson"])
        paths = [file["path"] for file in proof["files"]]
        if not isinstance(context.get("evidence_paths", []), list):
            raise WaystoneError("Evidence paths must be an array")
        context["evidence_paths"] = [*context.get("evidence_paths", []), *paths]
        fields["scope_paths"] = [context.get("workspace"), *context["evidence_paths"]]
        story = context.get("story_scope")
        proposed = value.get("scope", context.pop("scope", None))
        if proposed is not None:
            validate_scope(proposed)
        selected = self.catalog.resolve(context, confirmed=confirmed)
        if confirmed:
            if story and story != selected.scope:
                raise WaystoneError("Confirmation conflicts with the tracked story")
            return selected
        if selected.scope == "general" and not selected.evidence:
            selected = self.catalog.resolve(context, proposed=proposed or story)
        if (story and selected.scope != story) or (proposed and proposed.startswith("projects/")
                                                   and proposed != selected.scope):
            return Resolution(None, candidates=tuple(sorted(self.catalog.projects)))
        return selected

    def live(self, value, proof, *, signal_id=None):
        fields = self.candidate_fields(value)
        identity = policy.live_identity(value)
        resolved = self.live_scope(value, fields, proof)
        signals = None
        if signal_id is not None:
            signals = Signals(self.store)
            verify_scope(signals.get(signal_id), resolved.scope)
            if identity["evidence_type"] in policy.SKIP_REASONS:
                raise WaystoneError("Use signal --skip with an assessment reason")
            identity["event_id"] = "e-" + fingerprint([signal_id, identity["event_id"]])[:32]
        if "expected_revision" in value or "target_revision" in value:
            fields["target_revision"] = value.get("expected_revision", value.get("target_revision"))
        state = self.ops.read()
        row = {**fields, **identity, **proof, "scope": resolved.scope, "scope_evidence": list(resolved.evidence),
               "cutover": state.get("cutover"), "eligible": state["mode"] == "automatic", "status": "queued",
               "captured_at": now().date().isoformat(), "queued_at": now().isoformat(),
               "review_until": (now() + REVIEW_WINDOW).isoformat()}
        if not resolved.scope:
            row["candidate_project_ids"] = list(resolved.candidates)
        row["revision"] = revision_for(row)
        result = self.enqueue_live(row, state["paused"])
        if signals is not None and result["status"] in {
            "published", "duplicate", "pending", "queued", "needs_clarification",
            "auto_pending_publication", "approved_pending_publication", "revoked",
        }:
            signals.update(signal_id, status="assessed", reason="capture")
        return result

    def enqueue_live(self, row, paused):
        event_id = row["event_id"]
        path = self.queue_path(event_id)
        unavailable = paused
        if not unavailable:
            try:
                if self.candidate_revoked(row):
                    return receipt(row, "revoked", "revoked")
                existing = self.outcomes().get(event_id)
                if existing:
                    return self.terminal(existing)
            except FAILURES:
                # The restricted queue can still receive events while promotion is unsafe.
                unavailable = True
        if path.exists():
            row = self.store.json(path)
            if row["status"] in UNDECIDED:
                return self.exception_receipt(row)
        else:
            self.store.write_json(path, row)
        if unavailable:
            return receipt(row, row["status"], "promotion_paused" if paused else "store_unavailable")
        return self.attempt(row)

    def resolve_live(self, event_id, project):
        row = self.review_show(event_id)
        if row["status"] != "unresolved":
            raise WaystoneError("Only unresolved events need project confirmation")
        row.pop("would_change")
        resolved = self.live_scope({}, row, row, project)
        row.update(scope=resolved.scope, scope_evidence=list(resolved.evidence), status="queued")
        row.pop("candidate_project_ids", None)
        row["revision"] = revision_for(row)
        self.store.write_json(self.queue_path(event_id), row)
        return self.attempt(row)

    @staticmethod
    def exception_receipt(row):
        result = receipt(row, row["status"], row.get("reason", "manual_review"))
        if row["status"] == "unresolved":
            result.update(Resolution(None, candidates=row["candidate_project_ids"]).question())
            result["disposition"] = "unresolved"
        return result

    def terminal(self, outcome):
        if self.knowledge.revoked([outcome.get("record_id")], []):
            return receipt(outcome, "revoked", "revoked")
        return outcome

    def effective_mode(self, row):
        state = self.ops.read()
        if not state.get("cutover") or state["cutover"] != row.get("cutover"):
            return "review-only"
        return state["mode"]

    def scope_changed(self, row):
        scope = row["scope"]
        if not scope:
            return False
        if scope.startswith("projects/") and scope.split("/", 1)[1] not in self.catalog.projects:
            return True
        if "user confirmation" in row.get("scope_evidence", []):
            return False
        projects = {self.catalog.workspace(path) for path in row.get("scope_paths", [])} - {None}
        if projects:
            return projects != {scope.removeprefix("projects/")} or not scope.startswith("projects/")
        return bool({"workspace", "evidence path"}.intersection(row.get("scope_evidence", [])))

    def hold_scope(self, row):
        row.update(scope=None, scope_evidence=[], candidate_project_ids=sorted(self.catalog.projects))
        row["revision"] = revision_for(row)
        return self.isolate(row, "unresolved", "scope_changed")

    def decide(self, row):
        event_id = row["event_id"]
        if self.candidate_revoked(row):
            return self.finish(row, "revoked")
        if event_id in self.outcomes():
            return self.finish(row, "duplicate")
        if self.scope_changed(row):
            return self.hold_scope(row)
        if row.get("record_id") and any(
            candidate_record_id(earlier) == row["record_id"] and earlier["status"] in DECIDED
            and earlier["queued_at"] < row["queued_at"] for earlier in self.reviewable()
        ):
            return receipt(row, "queued", "earlier_publication")
        records = self.knowledge.all_records()
        target = records.get(row.get("record_id"))
        if row["revision"] != revision_for(row):
            return self.return_for_review(row, target, "changed_candidate")
        decision = policy.decide(row, target, self.knowledge.revocations(), self.effective_mode(row))
        row.update(reason=decision.reason, decided_at=iso_time(), decision_source="automatic")
        if decision.status == "skipped":
            self.ops.count("skipped", decision.reason)
            self.store.remove(self.queue_path(event_id))
            return receipt(row, "skipped", decision.reason)
        if decision.status == "blocked":
            return self.finish(row, "blocked")
        if any(outcome.get("rejection") == policy.change_key(row) for outcome in self.outcomes().values()):
            row["reason"] = "rejected_replay"
            return self.finish(row, "blocked")
        if row["scope"] and decision.reason not in {"stale_target", "invalid_target", "repeated_evidence"}:
            match = self.find_duplicate(event_id, row, records, before=row["queued_at"])
            if match:
                return self.link_duplicate(row, *match)
        if not target and any(r.metadata["scope"] == row["scope"] and r.metadata["tier"] == "current"
                              and r.title.casefold() == row["title"].casefold() for r in records.values()):
            decision = policy.Decision("pending", "conflicting_evidence")
        if decision.reason == "stale_target":
            row["target_revision"] = target.revision
            row["revision"] = revision_for(row)
        if decision.status in UNDECIDED:
            return self.isolate(row, decision.status, decision.reason)
        row.update(status=decision.status, policy_version=policy.POLICY_VERSION)
        row["binding"] = policy.binding(row)
        self.store.write_json(self.queue_path(event_id), row)
        return self._publish(row)

    def link_duplicate(self, row, owner_event, owner_record):
        if owner_record:
            copies = copy_keys(row["title"], row["lesson"], row["sources"])
            self.knowledge.add_provenance(owner_record, copies)
        row.update(reason="identical_lesson", duplicate_of=owner_event)
        return self.finish(row, "duplicate", owner_record)

    def isolate(self, row, status, reason):
        row.update(status=status, reason=reason, review_until=(now() + REVIEW_WINDOW).isoformat())
        self.store.write_json(self.queue_path(row["event_id"]), row)
        self.ops.notice("review:" + row["event_id"])
        return self.exception_receipt(row)

    def attempt(self, row):
        try:
            return self.publish(row)
        except FAILURES as error:
            self.store.report(self.queue_path(row["event_id"]), error)
            return receipt(row, row["status"], "publication_failed")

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

    def find_duplicate(self, event_id, fields, records, *, before=None):
        stored = self.outcomes().get(event_id)
        if stored:
            return event_id, stored.get("record_id")
        kind = fields["kind"]
        content = (fields["scope"], fields["lesson"], kind, fields.get("time_sensitive", False))
        for row in self.reviewable():
            if before and (row["event_id"] == event_id or row["queued_at"] >= before):
                continue
            if row["event_id"] == event_id or (
                row["title"] == fields["title"]
                and (row["scope"], row["lesson"], row["kind"], row.get("time_sensitive", False)) == content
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
                and (before or record.title == fields["title"])
                and (record.metadata["scope"], record.body, record.metadata.get("kind"),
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
            if candidate["status"] in UNDECIDED and datetime.fromisoformat(candidate["review_until"]) <= now():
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
            [candidate_record_id(candidate), candidate.get("transition_record")], candidate["sources"], marks,
            copies=copy_keys(candidate["title"], candidate["lesson"], candidate["sources"]),
        )

    @staticmethod
    def preference_target(candidate, records):
        """Only bind a prompt preference to an unambiguous topic for human review."""
        if (candidate.get("record_id") or candidate.get("origin") != "prompt"
                or candidate["kind"] != "preference"):
            return None
        matches = [r for r in records.values()
                   if r.metadata["scope"] == candidate["scope"] and r.metadata["tier"] == "current"
                   and r.metadata["status"] == "current" and r.metadata.get("kind") == "preference"
                   and r.title.casefold() == candidate["title"].casefold()]
        if len(matches) > 1:
            raise WaystoneError("Multiple current preferences match. Resolve the conflicting topics first")
        return matches[0] if matches else None

    def review_show(self, event_id):
        self.expire()
        self.queue_path(event_id)
        candidate = next((item for item in self.reviewable() if item["event_id"] == event_id), None)
        if candidate is None:
            raise WaystoneError("No candidate with that ID")
        records = self.knowledge.all_records()
        target = records.get(candidate.get("record_id"))
        if candidate["status"] == "pending":
            preference = self.preference_target(candidate, records)
            if preference:
                target = preference
                candidate["record_id"] = preference.id
                self.return_for_review(candidate, target, "conflicting_evidence")
        if target and target.metadata["scope"] != candidate["scope"]:
            target = None
        if candidate["status"] == "pending" and candidate["revision"] != revision_for(candidate):
            self.return_for_review(candidate, target)
        return {**candidate, "would_change": target.response(self.store.root) if target else None}

    def renew(self, event_id):
        candidate = self.review_show(event_id)
        if candidate["status"] not in UNDECIDED:
            raise WaystoneError("Only undecided proposals can be renewed")
        candidate.pop("would_change")
        candidate["review_until"] = (now() + REVIEW_WINDOW).isoformat()
        self.store.write_json(self.queue_path(event_id), candidate)
        return {"status": candidate["status"], "event_id": event_id, "review_until": candidate["review_until"]}

    def reject(self, event_id):
        candidate = self.review_show(event_id)
        if candidate["status"] not in UNDECIDED:
            raise WaystoneError("Only undecided proposals can be rejected")
        candidate.update(reason="user_rejected", decision_source="user", decided_at=iso_time())
        return self.finish(candidate, "rejected")

    def approve(self, event_id, revision):
        existing = self.outcomes().get(event_id)
        if existing and existing["status"] == "revoked":
            return existing
        if existing and existing["status"] == "published" and existing.get("revision") == revision:
            if self.knowledge.revoked([existing["record_id"]], []):
                return {"status": "revoked", "event_id": event_id}
            return existing
        candidate = self.review_show(event_id)
        if candidate["status"] != "pending":
            raise WaystoneError("Only resolved review exceptions can be approved")
        if candidate.get("record_id"):
            self.finish_earlier_publication(candidate["record_id"], exclude=event_id)
        if candidate["revision"] != revision:
            raise WaystoneError("Candidate revision changed. Review it again before approving")
        candidate.pop("would_change")
        candidate.update(status="approved_pending_publication", approved_revision=revision,
                         decision_source="user", reason="user_approved", decided_at=iso_time())
        self.store.write_json(self.queue_path(event_id), candidate)
        return self.publish(candidate)

    def finish_earlier_publication(self, record_id, *, exclude=None):
        for candidate in self.reviewable():
            if (candidate_record_id(candidate) != record_id or candidate["event_id"] == exclude
                    or candidate["status"] not in DECIDED):
                continue
            result = self.publish(candidate)
            if result["status"] == "needs_review":
                raise WaystoneError("An interrupted correction needs review before another correction")

    def publish(self, candidate):
        if self.ops.read()["paused"]:
            return receipt(candidate, candidate["status"], "promotion_paused")
        try:
            if candidate["status"] == "queued":
                result = self.decide(candidate)
            else:
                result = self._publish(candidate)
        except FAILURES as error:
            self.ops.fail_event(candidate["event_id"], error)
            raise
        self.ops.clear_failure(candidate["event_id"])
        return result

    def _publish(self, candidate):
        if self.candidate_revoked(candidate):
            return self.finish(candidate, "revoked")
        if candidate["event_id"] in self.outcomes():
            return self.finish(candidate, "duplicate")
        record_id = candidate_record_id(candidate)
        records = self.knowledge.all_records()
        current = records.get(record_id)
        if current is None or current.metadata.get("event_id") != candidate["event_id"]:
            preference = self.preference_target(candidate, records)
            if preference:
                candidate["record_id"] = preference.id
                return self.return_for_review(candidate, preference, "conflicting_evidence")
            exception = self.revalidate(candidate, current)
            if exception:
                return exception
            current = self.write_record(candidate, record_id, current)
        if (candidate.get("follow_up") and "prior_status" in current.metadata
                and current.metadata["prior_status"] != current.metadata["status"]
                and revision_for(candidate) == candidate["revision"]):
            self.nominate_transition(candidate, current)
        self.history.groups()
        self.knowledge.route()
        self.knowledge.restore_index()
        candidate["record_revision"] = current.revision
        return self.finish(candidate, "published", record_id)

    def revalidate(self, candidate, current):
        if candidate.get("record_id") and (current is None or current.metadata["scope"] != candidate["scope"]
                                           or current.metadata["tier"] != "current"):
            return self.finish(candidate, "invalidated")
        if current and current.revision != candidate.get("target_revision"):
            return self.return_for_review(candidate, current, "stale_target")
        revision = revision_for(candidate)
        if candidate["status"] == "approved_pending_publication":
            if candidate.get("approved_revision") != revision:
                return self.return_for_review(candidate, current)
            return None
        if candidate["revision"] != revision:
            return self.return_for_review(candidate, current, "changed_candidate")
        if self.scope_changed(candidate):
            return self.hold_scope(candidate)
        verdict = policy.decide(candidate, current, self.knowledge.revocations(), self.effective_mode(candidate))
        if (candidate.get("binding") != policy.binding(candidate)
                or candidate.get("policy_version") != policy.POLICY_VERSION
                or candidate.get("decision_source") != "automatic"
                or verdict.status != candidate["status"] or verdict.reason != candidate["reason"]):
            candidate["status"] = "queued"
            return self.decide(candidate)
        return None

    def write_record(self, candidate, record_id, previous):
        if previous is not None:
            self.knowledge.add_provenance(record_id, previous.copy_ids)
            self.history.snapshot(previous, candidate)
            if candidate.get("follow_up"):
                candidate["prior_status"] = previous.metadata["status"]
        self.knowledge.add_provenance(record_id, copy_keys(
            candidate["title"], candidate["lesson"], candidate["sources"]
        ))
        record = self.topic_record(candidate, record_id)
        self.knowledge.put(record)
        return record

    def topic_record(self, candidate, record_id):
        meta = {key: candidate[key] for key in ("scope", "sources", "event_id", "kind", "scope_evidence",
                                               "story_id", "task_id", "group", "time_sensitive",
                                               "evidence_fingerprint", "decision_source", "reason",
                                               "policy_version", "decided_at", "observed_at", "prior_status") if key in candidate}
        if candidate.get("quality") == "verified" and candidate.get("files"):
            meta["source_digests"] = [file["digest"] for file in candidate["files"]]
        tier = "recent" if candidate["kind"] == "after_action" and not candidate.get("record_id") else "current"
        if "transition_record" in candidate:
            meta["record_ids"] = [candidate["transition_record"]]
        meta.update(id=record_id, status=candidate.get("new_status", "current"), tier=tier,
                    confirmed_on=now().date().isoformat())
        path = record_directory(self.store, candidate["scope"], tier) / f"{record_id}.md"
        return Record(meta, candidate["title"], candidate["lesson"], path)

    def nominate_transition(self, candidate, record):
        action = candidate["follow_up"]
        if action.casefold() == candidate["lesson"].casefold():
            return
        event_id = "e-" + fingerprint([record.id, candidate["target_revision"], record.revision])[:32]
        if self.queue_path(event_id).exists() or event_id in self.outcomes():
            return
        row = {key: candidate[key] for key in ("scope", "scope_evidence", "sources", "story_id", "task_id")
               if key in candidate}
        row.update(event_id=event_id, transition_record=record.id, title="Follow-up on " + record.title,
                   lesson=action, kind="transition", queued_at=iso_time(), captured_at=now().date().isoformat())
        row["revision"] = revision_for(row)
        self.isolate(row, "pending", "transition_follow_up")

    def return_for_review(self, candidate, current, reason="changed_candidate"):
        if candidate.get("record_id") and current is None:
            return self.finish(candidate, "invalidated")
        for key in ("approved_revision", "binding", "policy_version", "decision_source", "decided_at"):
            candidate.pop(key, None)
        candidate["target_revision"] = current.revision if current else None
        candidate["revision"] = revision_for(candidate)
        self.isolate(candidate, "pending", reason)
        return {**receipt(candidate, "needs_review", reason), "revision": candidate["revision"]}

    def finish(self, candidate, status, record_id=None):
        event_id = candidate["event_id"]
        outcomes = self.outcomes()
        if event_id in outcomes and status != "revoked":
            self.store.remove(self.queue_path(event_id))
            return self.terminal(outcomes[event_id])
        outcome = receipt(candidate, status, candidate.get("reason", status))
        outcome.update({key: candidate[key] for key in (
            "revision", "transition_record", "decision_source", "decided_at", "duplicate_of", "policy_version", "record_revision"
        ) if key in candidate})
        if record_id is not None:
            outcome["record_id"] = record_id
        if status == "published":
            outcome.update(published_at=now().isoformat(), queued_at=candidate["queued_at"],
                           decision_source=candidate.get("decision_source", "user"),
                           reason=candidate.get("reason", "user_approved"))
        if status == "rejected":
            outcome["rejection"] = policy.change_key(candidate)
        if status in {"expired", "invalidated", "revoked"}:
            outcome = receipt(candidate, status, status)
        outcomes[event_id] = outcome
        self.store.write_json(self.outcomes_path, outcomes)
        self.store.remove(self.queue_path(event_id))
        return outcome

    def process(self, *, worker=False, limit=20):
        outcomes = []
        completed = self.outcomes()
        failures = self.ops.failures()
        for row in sorted(self.candidates(), key=lambda row: row["queued_at"]):
            if len(outcomes) >= limit:
                break
            event_id = row["event_id"]
            if event_id in completed:
                self.store.remove(self.queue_path(event_id))
                self.ops.clear_failure(event_id)
                outcomes.append(self.terminal(completed[event_id]))
            elif row["status"] in UNDECIDED:
                if datetime.fromisoformat(row["review_until"]) <= now():
                    outcomes.append(self.finish(row, "expired"))
            elif self.ops.due(failures.get(event_id), worker):
                outcomes.append(self.attempt(row))
        return {"processed": outcomes}

    def status(self):
        state = self.ops.read()
        unavailable = state["paused"]
        try:
            outcomes = self.outcomes()
        except FAILURES:
            outcomes = {}
            unavailable = True
        if not unavailable:
            try:
                self.expire()
                outcomes = self.outcomes()
                records = self.knowledge.all_records()
                pending = self.reviewable()
            except FAILURES:
                unavailable = True
        if unavailable:
            records = {}
            pending = self.candidates()
        decisions = Counter(row["status"] for row in [*pending, *outcomes.values()])
        decisions["skipped"] = sum(state.get("skipped", {}).values())
        recent = []
        for row in sorted(outcomes.values(), key=lambda r: r.get("published_at", ""), reverse=True):
            record = records.get(row.get("record_id"))
            if record and row["status"] == "published" and row["event_id"] == record.metadata.get("event_id"):
                recent.append({**row, "sources": record.metadata["sources"], "record_revision": record.revision})
        result = {
            **capture_status(self.store), **state, "queued": len(pending),
            "oldest_outstanding_event": min((r["queued_at"] for r in pending), default=None),
            "last_successful_drain": state.get("last_successful_drain"),
            "decisions": decisions, "recent_publications": recent[:10],
            "failure_reasons": state.get("failure_reasons", {}), "notices": state.get("notices", []),
            "awaiting_review": sum(row["status"] in UNDECIDED for row in pending),
            "pending_publications": sum(row["status"] in DECIDED for row in pending),
            "expired": decisions["expired"], "processing_failures": self.ops.failures(),
            "index": "unknown" if unavailable else self.knowledge.index_state(records),
        }
        if result["notices"]:
            self.ops.update(notices=[])
        return result
