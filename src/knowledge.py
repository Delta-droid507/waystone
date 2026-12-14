from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sqlite3

from .scope import SHARED_SCOPES, validate_scope
from .store import WaystoneError, fingerprint, identifier, iso_date, sync_directory, text_field


STATUSES = frozenset({"current", "superseded", "retired"})
MARKER = "<!-- waystone "
INDEX_VERSION = 2
SCHEMA = f"""
PRAGMA user_version = {INDEX_VERSION};
CREATE TABLE memory_records (
    record_id TEXT NOT NULL UNIQUE,
    scope TEXT NOT NULL,
    status TEXT NOT NULL,
    tier TEXT NOT NULL,
    kind TEXT NOT NULL,
    revision TEXT NOT NULL
);
CREATE VIRTUAL TABLE memory_fts USING fts5(title, body, tokenize='unicode61');
CREATE VIRTUAL TABLE memory_stemmed USING fts5(title, body, tokenize='porter unicode61');
"""


def sources(value):
    if not isinstance(value, list) or not value:
        raise WaystoneError("Provide at least one source reference")
    return list(dict.fromkeys(text_field(item, "Source reference", single_line=True) for item in value))


def copy_keys(title, body, references):
    return {fingerprint([title.strip(), body.strip(), fingerprint(ref)]) for ref in sources(references)}


def member_copy_keys(member):
    copies = member.get("copy_ids")
    if copies is not None:
        return set(copies)
    if member["summary"].endswith("…"):
        return set()
    previous = member["summary"].split(" Previous status:", 1)[0]
    return copy_keys(member["title"], previous, member["sources"])


@dataclass(frozen=True)
class Record:
    metadata: dict
    title: str
    body: str
    path: Path

    @property
    def id(self):
        return self.metadata["id"]

    @property
    def revision(self):
        return fingerprint([self.metadata, self.title, self.body])

    @property
    def copy_ids(self):
        return set(self.metadata.get("copy_ids", [])) | copy_keys(self.title, self.body, self.metadata["sources"])

    def markdown(self):
        header = json.dumps(self.metadata, ensure_ascii=False, sort_keys=True).replace("--", r"\u002d\u002d")
        return f"{MARKER}{header} -->\n# {self.title}\n\n{self.body}\n"

    def response(self, root, *, excerpt=None):
        details = {**self.metadata, "title": self.title, "path": str(self.path.relative_to(root))}
        details.pop("source_digests", None)
        if self.metadata.get("time_sensitive"):
            details["verification_required"] = True
        if excerpt is None:
            return {**details, "body": self.body, "revision": self.revision}
        return {**details, "excerpt": excerpt}


def read_record(store, path, tier):
    raw = store.read(path)
    lines = raw.splitlines()
    if len(lines) < 3 or not lines[0].startswith(MARKER) or not lines[0].endswith(" -->"):
        raise WaystoneError(f"Invalid Waystone record at {path.relative_to(store.root)}")
    if not lines[1].startswith("# "):
        raise WaystoneError("Knowledge records require a Markdown title")
    meta = json.loads(lines[0][len(MARKER):-4])
    if not isinstance(meta, dict):
        raise WaystoneError("Record metadata must be an object")
    identifier(meta.get("id"), "record ID")
    validate_scope(meta.get("scope"))
    iso_date(meta.get("confirmed_on"))
    sources(meta.get("sources"))
    if meta.get("status") not in STATUSES or meta.get("tier") != tier:
        raise WaystoneError("Invalid knowledge status or history tier")
    expected = record_directory(store, meta["scope"], tier)
    if path.parent != expected:
        raise WaystoneError("Record scope does not match its directory")
    if tier != "monthly" and path.stem != meta["id"]:
        raise WaystoneError("Record ID does not match its filename")
    title = text_field(lines[1][2:], "Record title", single_line=True)
    return Record(meta, title, text_field("\n".join(lines[2:]), "Record body"), path)


def record_directory(store, scope, tier):
    if tier == "current":
        return store.path("store/knowledge", "topics", validate_scope(scope))
    return store.path("store/knowledge", "history", tier, validate_scope(scope))


def monthly_record(path, summary_id, scope, members):
    members = sorted(members, key=lambda member: (member["date"], member["id"]))
    metadata = {
        "id": summary_id, "scope": scope, "confirmed_on": members[-1]["date"],
        "status": "current", "tier": "monthly", "members": members,
        "time_sensitive": any(member.get("time_sensitive", False) for member in members),
        "sources": sorted({source for member in members for source in member["sources"]}),
        "record_ids": sorted({item for member in members for item in [member["id"], *member["record_ids"]]}),
    }
    body = "\n\n".join(
        f"- {member['date']} · {member['status']} · `{member['id']}` · {member['title']}\n"
        f"  {member['summary']}\n  Sources: {', '.join(member['sources'])}"
        for member in members
    )
    return Record(metadata, f"History for {path.stem}", body, path)


def literal_expression(query):
    phrases = []
    for phrase, word in re.findall(r'"([^"]*)"|([^\s"]+)', query):
        tokens = re.findall(r"[^\W_]+", phrase or word, re.UNICODE)
        if tokens:
            phrases.append('"' + " ".join(tokens) + '"')
    return " AND ".join(phrases)


class Knowledge:
    def __init__(self, store):
        self.store = store
        self.index = store.path("store/state", "search.sqlite3")

    def revocations(self):
        path = self.store.path("store/state", "revocations.jsonl")
        if not path.exists():
            return []
        rows = [json.loads(line) for line in self.store.read(path).splitlines() if line.strip()]
        for row in rows:
            if not isinstance(row, dict):
                raise WaystoneError("Revocation state is invalid")
            for keys in (row.get("record_ids"), row.get("source_ids"), row.get("copy_ids", [])):
                if not isinstance(keys, list) or any(not isinstance(key, str) or not key for key in keys):
                    raise WaystoneError("Revocation state is invalid")
        return rows

    def revoked(self, ids, references, revocations=None, *, copies=()):
        if revocations is None:
            revocations = self.revocations()
        source_ids = {fingerprint(reference.strip()) for reference in references}
        ids, copies = set(ids), set(copies)
        return any(ids.intersection(row["record_ids"]) or source_ids.intersection(row["source_ids"])
                   or copies.intersection(row.get("copy_ids", [])) for row in revocations)

    def visible(self, record, revocations, scopes=None):
        scope = record.metadata["scope"]
        if record.metadata["tier"] == "monthly":
            members = [
                member for member in record.metadata["members"]
                if self.in_scope(member["record_ids"], scope, scopes) and not self.revoked(
                    [member["id"], *member["record_ids"]], member["sources"], revocations,
                    copies=member_copy_keys(member),
                )
            ]
            if not members:
                return None
            if len(members) != len(record.metadata["members"]):
                return monthly_record(record.path, record.id, record.metadata["scope"], members)
            return record
        ids = [record.id, *record.metadata.get("record_ids", [])]
        if not self.in_scope(ids, scope, scopes):
            return None
        return None if self.revoked(ids, record.metadata["sources"], revocations,
                                    copies=record.copy_ids) else record

    @staticmethod
    def in_scope(ids, scope, scopes):
        return scopes is None or all(scopes.get(related, scope) == scope for related in ids)

    def provenance_path(self):
        return self.store.path("store/state", "provenance.json")

    def provenance(self):
        return self.store.json(self.provenance_path(), default={})

    def add_provenance(self, record_id, copies):
        rows = self.provenance()
        entry = rows.get(record_id, {})
        if isinstance(entry, list):
            entry = {"legacy_source_ids": entry}
        saved = set(entry.get("copy_ids", []))
        revised = saved | set(copies)
        if revised != saved:
            rows[record_id] = {**entry, "copy_ids": sorted(revised)}
            self.store.write_json(self.provenance_path(), rows)

    def all_records(self, *, include_revoked=False):
        result = {}
        revocations = [] if include_revoked else self.revocations()
        tiers = {"current": "store/knowledge/topics", "recent": "store/knowledge/history/recent",
                 "monthly": "store/knowledge/history/monthly"}
        duplicates = set()
        for tier, directory in tiers.items():
            for path in self.store.files(directory, "*.md", tolerate_errors=True):
                if path.name == "README.template.md":
                    continue
                try:
                    record = read_record(self.store, path, tier)
                    record = record if include_revoked else self.visible(record, revocations)
                except (OSError, WaystoneError, ValueError, TypeError, KeyError) as error:
                    self.store.report(path, error)
                    continue
                if record is None:
                    continue
                if include_revoked:
                    # Cleanup has to inspect both copies of a duplicate ID.
                    result[str(path)] = record
                else:
                    if record.id in result or record.id in duplicates:
                        duplicates.add(record.id)
                        self.store.report(path, WaystoneError("Duplicate record ID"))
                    result[record.id] = record
        if include_revoked:
            return result
        for key in duplicates:
            result.pop(key, None)
        scopes = {record.id: record.metadata["scope"] for record in result.values()
                  if record.metadata["tier"] == "current"}
        visible = (self.visible(record, revocations, scopes) for record in result.values())
        return {record.id: record for record in visible if record is not None}

    def put(self, record):
        self.store.write(record.path, record.markdown())

    def rescope(self, record_id, scope):
        record = self.all_records().get(identifier(record_id, "record ID"))
        if not record or record.metadata["tier"] != "current":
            raise WaystoneError("Only a current topic can change scope")
        if record.metadata["scope"] != scope:
            marker = self.store.path("store/state", "scope-change.json")
            self.store.write_json(marker, {
                "previous": str(record.path.relative_to(self.store.root)), "revision": record.revision,
                "metadata": {**record.metadata, "scope": scope, "scope_evidence": ["user-confirmed scope change"]},
                "title": record.title, "body": record.body,
            })
            self.resume_scope_change()
        return {"id": record_id, "scope": scope, "status": "scoped"}

    def resume_scope_change(self):
        marker = self.store.path("store/state", "scope-change.json")
        change = self.store.json(marker)
        if change is None:
            return False
        meta = change["metadata"]
        record_id = identifier(meta["id"], "record ID")
        previous = self.store.path(change["previous"])
        target = self.store.path(record_directory(self.store, meta["scope"], "current"), f"{record_id}.md")
        record = Record(meta, change["title"], change["body"], target)
        if previous.exists() and read_record(self.store, previous, "current").revision != change["revision"]:
            self.store.remove(marker)
            raise WaystoneError("The record was edited before the scope change finished. Review and retry")
        if target.exists() and read_record(self.store, target, "current").revision != record.revision:
            raise WaystoneError("A different record is already at the new scope")
        self.store.remove(previous)
        if not self.revoked([record_id], meta["sources"], copies=record.copy_ids):
            self.put(record)
        self.store.remove(marker)
        return True

    def restore_index(self, records=None):
        records = self.all_records() if records is None else records
        temporary = self.store.path("store/state", "search.rebuild.sqlite3")
        self.store.remove(temporary)
        try:
            with closing(sqlite3.connect(temporary)) as connection, connection:
                connection.executescript(SCHEMA)
                self._populate(connection, records)
            temporary.chmod(0o600)
            temporary.replace(self.index)
            sync_directory(self.index.parent)
        finally:
            self.store.remove(temporary)
        return len(records)

    @staticmethod
    def _populate(connection, records):
        for record in records.values():
            meta = record.metadata
            cursor = connection.execute(
                "INSERT INTO memory_records VALUES (?, ?, ?, ?, ?, ?)",
                (record.id, meta["scope"], meta["status"], meta["tier"], meta.get("kind", "lesson"),
                 record.revision),
            )
            for table in ("memory_fts", "memory_stemmed"):
                connection.execute(f"INSERT INTO {table}(rowid, title, body) VALUES (?, ?, ?)",
                                   (cursor.lastrowid, record.title, record.body))

    def index_state(self, records=None):
        records = self.all_records() if records is None else records
        if not self.index.exists():
            return "missing"
        try:
            with closing(self._read_index()) as connection:
                return "current" if self._index_matches(connection, records) else "stale"
        except sqlite3.Error:
            return "unavailable"
    @staticmethod
    def _index_matches(connection, records):
        version, = connection.execute("PRAGMA user_version").fetchone()
        if version != INDEX_VERSION:
            return False
        indexed = dict(connection.execute("SELECT record_id, revision FROM memory_records"))
        return indexed == {record.id: record.revision for record in records.values()}

    def _read_index(self):
        return sqlite3.connect(f"{self.index.as_uri()}?mode=ro", uri=True)

    @staticmethod
    def eligible(record, resolution, history):
        return record.metadata["scope"] in resolution.allowed and (
            history or (record.metadata["tier"] == "current" and record.metadata["status"] == "current"))

    def search(self, query, resolution, history):
        expression = literal_expression(query)
        if not expression:
            return []
        return [record.response(self.store.root, excerpt=excerpt)
                for record, excerpt in self.match([expression], resolution, self.all_records(), history=history)]

    def match(self, expressions, resolution, records, *, history=False, stemmed=False):
        if not expressions:
            return []
        if self.index.is_file():
            try:
                with closing(self._read_index()) as connection:
                    if self._index_matches(connection, records):
                        return self._matches(connection, expressions, resolution, records, history, stemmed)
            except sqlite3.Error:
                pass
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.executescript(SCHEMA)
            self._populate(connection, records)
            return self._matches(connection, expressions, resolution, records, history, stemmed)

    def _matches(self, connection, expressions, resolution, records, history, stemmed):
        params = sorted(resolution.allowed)
        placeholders = ",".join("?" for _ in params)
        table = "memory_stemmed" if stemmed else "memory_fts"
        weights = ", 5, 1" if stemmed else ""
        limit = 3 if stemmed else 5
        tier_filter = "" if history else "AND m.tier = 'current' AND m.status = 'current'"
        kind_filter = "AND m.kind NOT IN ('instruction', 'preference')" if stemmed else ""
        query = f"""SELECT m.record_id, m.revision, snippet({table}, -1, '[', ']', ' … ', 18)
                    FROM {table} JOIN memory_records m ON m.rowid = {table}.rowid
                    WHERE {table} MATCH ? AND m.scope IN ({placeholders}) {tier_filter} {kind_filter}
                    ORDER BY bm25({table}{weights}), m.record_id"""
        for expression in expressions:
            rows = connection.execute(query, [expression, *params])
            result = []
            for record_id, revision, excerpt in rows:
                record = records.get(record_id)
                if record and record.revision == revision and self.eligible(record, resolution, history):
                    result.append((record, excerpt))
                    if len(result) == limit:
                        break
            if result:
                return result
        return []

    def show(self, record_id, resolution, history):
        return self.get(record_id, resolution, history).response(self.store.root)

    def get(self, record_id, resolution, history):
        record_id = identifier(record_id, "record ID")
        records = self.all_records()
        record = records.get(record_id)
        if history and record is None:
            record = next((candidate for candidate in records.values()
                           if record_id in {member["id"] for member in candidate.metadata.get("members", [])}), None)
        if record is None or not self.eligible(record, resolution, history):
            raise WaystoneError("No eligible record with that ID")
        return record

    def routes(self, allowed=SHARED_SCOPES, *, group=None):
        records = [record for record in self.all_records().values() if record.metadata["scope"] in allowed]
        current = [record for record in records if record.metadata["tier"] == "current"
                   and record.metadata["status"] == "current"]
        history = {}
        for record in records:
            meta = record.metadata
            if meta["tier"] == "current":
                continue
            members = meta["members"] if meta["tier"] == "monthly" else [{
                "group": meta.get("group", "reviews"), "id": record.id, "title": record.title,
                "date": meta["confirmed_on"],
            }]
            for member in members:
                try:
                    name = identifier(member["group"], "history group")
                except (KeyError, WaystoneError) as error:
                    self.store.report(record.path, error)
                    continue
                key = meta["scope"], name
                history.setdefault(key, {})[member["id"]] = member

        if group is not None:
            identifier(group, "history group")
            output = [f"# {group.title()}", ""]
            for (scope, name), members in sorted(history.items()):
                if name != group:
                    continue
                output.extend([f"## {scope.title()}", ""])
                for member in sorted(members.values(), key=lambda item: (item["date"], item["id"])):
                    output.append(f"- **Read when** {member['title']} applies. Record `{member['id']}`.")
                output.append("")
            return "\n".join(output)

        output = ["# Knowledge", "", "Open a record ID with `waystone show` and the relevant request context.", ""]
        scopes = sorted({record.metadata["scope"] for record in current}
                        | {scope for scope, _ in history} | {"development"})
        for scope in scopes:
            output.extend([f"## {scope.title()}", ""])
            for record in sorted(current, key=lambda item: (item.title, item.id)):
                if record.metadata["scope"] == scope:
                    output.append(f"- **Read when** {record.title} applies. Record `{record.id}`.")
            for group_scope, name in sorted(history):
                if group_scope == scope:
                    output.append(f"- **Read when** looking for {name} history. "
                                  f"Run `waystone route --group {name}` with the same context.")
            output.append("")
        return "\n".join(output)

    def clear_legacy_views(self):
        # Older versions wrote these derived views to the knowledge tree.
        paths = [self.store.root / "store/knowledge/routes.md"]
        paths.extend(path for path in self.store.files("store/knowledge/history/groups", "*.md",
                                                       tolerate_errors=True)
                     if path.name != "README.template.md")
        legacy = self.store.root / "store/knowledge/README.md"
        try:
            if legacy.is_file() and self.store.read(legacy).startswith(
                    "# Knowledge\n\nOpen a record ID with `waystone show`"):
                paths.append(legacy)
        except (OSError, WaystoneError, UnicodeError) as error:
            self.store.report(legacy, error)
        for path in paths:
            try:
                self.store.remove(path)
            except (OSError, WaystoneError) as error:
                self.store.report(path, error)
