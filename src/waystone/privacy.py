import json

from .store import WaystoneError, fingerprint, identifier, iso_time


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
        if marker is not None and not any(record_id in row["record_ids"] for row in revocations):
            revocations.append(marker)
            path = self.store.path("store/state", "revocations.jsonl")
            self.store.write(path, "".join(json.dumps(row, sort_keys=True) + "\n" for row in revocations))
        if not any(record_id in row["record_ids"] for row in revocations):
            raise WaystoneError("No record or historical event with that ID")
        self.purge()
        self.knowledge.restore_index()
        return {"status": "forgotten", "record_id": record_id}

    def marker(self, record_id, records):
        ids = {record_id}
        references = set()
        found = False
        for record in records.values():
            if record.metadata["tier"] == "monthly":
                for member in record.metadata["members"]:
                    member_ids = {member["id"], *member["record_ids"]}
                    if record_id == record.id or record_id in member_ids:
                        ids.update(member_ids)
                        references.update(member["sources"])
                        found = True
            elif record_id == record.id or record_id in record.metadata.get("record_ids", []):
                ids.update([record.id, *record.metadata.get("record_ids", [])])
                references.update(record.metadata["sources"])
                found = True
        if not found:
            return None
        # A request to forget a historical event also revokes its published lesson.
        for record in records.values():
            if record.id in ids and record.metadata["tier"] != "monthly":
                references.update(record.metadata["sources"])
        provenance = self.knowledge.provenance()
        source_ids = {fingerprint(reference) for reference in references}
        source_ids.update(item for id_ in ids for item in provenance.get(id_, []))
        return {"record_ids": sorted(ids), "source_ids": sorted(source_ids),
                "forgotten_at": iso_time()}

    def purge(self):
        marks = self.knowledge.revocations()
        if not marks:
            return
        for record in self.knowledge.all_records(include_revoked=True).values():
            ids = [record.id, *record.metadata.get("record_ids", [])]
            if self.knowledge.revoked(ids, record.metadata["sources"], marks):
                self.store.remove(record.path)
        for candidate in self.learning.candidates():
            ids = [candidate.get("record_id"), "m-" + candidate["event_id"][2:]]
            if self.knowledge.revoked(ids, candidate["sources"], marks):
                self.learning.finish(candidate, "revoked")
        self.scrub_staging(marks)
        self.history.groups()
        self.knowledge.route()

    def scrub_staging(self, marks):
        source_ids = {source for mark in marks for source in mark["source_ids"]}
        record_ids = {record_id for mark in marks for record_id in mark["record_ids"]}
        manifest_path = self.store.path("workspace/imports", "manifest.json")
        for path in self.store.files("workspace/imports", "*.json"):
            if path == manifest_path:
                continue
            payload = self.store.json(path)
            if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
                continue
            remaining = [entry for entry in payload["entries"] if not (
                entry.get("record_id") in record_ids or source_ids.intersection(
                    fingerprint(source) for source in entry.get("sources", [])
                )
            )]
            if len(remaining) != len(payload["entries"]):
                self.store.write_json(path, {**payload, "entries": remaining})
        manifest = self.store.json(manifest_path, default={})
        outcomes = self.learning.outcomes()
        for row in manifest.values():
            if source_ids.intersection(row.get("source_ids", [])) or (
                outcomes.get(row.get("event_id"), {}).get("record_id") in record_ids
            ):
                row["disposition"] = "revoked"
        if manifest:
            self.store.write_json(manifest_path, manifest)
