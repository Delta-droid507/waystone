"""Small, scoped handoffs for retrieval agents and readers."""
from contextlib import closing
import re
import sqlite3

from .evidence import compare, prepare_check


# This filter affects conversational recall only. Search retains literal query semantics.
FILLER = frozenset("""
a an and are as at be by can do does for from how i in is it me my of on or our
please should that the this to we what when where which who why with would you
""".split())


def ranked(records, query):
    """Stem English inflections without changing the persistent, literal search index."""
    words = dict.fromkeys(re.findall(r"[^\W_]+", query.casefold()))
    terms = [f'"{word}"' for word in words if word not in FILLER][:64]
    if not terms or not records:
        return []
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE topics USING fts5(title, body, tokenize='porter unicode61')")
        db.executemany("INSERT INTO topics VALUES (?, ?)", ((r.title, r.body) for r in records))
        sql = """SELECT rowid FROM topics WHERE topics MATCH ?
                 ORDER BY bm25(topics, 5, 1), rowid LIMIT 3"""
        rows = db.execute(sql, (" AND ".join(terms),)).fetchall()
        if not rows and len(terms) > 1:
            rows = db.execute(sql, (" OR ".join(terms),)).fetchall()
        return [records[row - 1] for row, in rows]


def brief(record, full):
    meta = record.metadata
    result = {"id": record.id, "title": record.title, "scope": meta["scope"],
              "kind": meta.get("kind", "lesson"), "confirmed_on": meta["confirmed_on"]}
    if meta.get("time_sensitive"):
        result["verification_required"] = True
    if not full and (len(record.body) > 800 or sum(map(len, meta["sources"])) > 512):
        result["needs_show"] = True
    else:
        result.update(finding=record.body, sources=meta["sources"])
    return result


def recall(knowledge, resolution, query, context, answer):
    current = sorted((r for r in knowledge.all_records().values()
                      if knowledge.eligible(r, resolution, False)), key=lambda r: r.id)
    instructions, preferences, lessons, linked = {}, [], [], []
    for record in current:
        meta = record.metadata
        if meta.get("kind") == "instruction":
            instructions[record.id] = record.title
        elif meta.get("kind") == "preference":
            preferences.append(answer.describe(record))
        else:
            lessons.append(record)
            if any(context.get(k) and context[k] == meta.get(k) for k in ("task_id", "story_id")):
                linked.append(record)
    matches = ranked(lessons, query)
    linked.sort(key=lambda r: (bool(context.get("task_id") and r.metadata.get("task_id") == context["task_id"]),
                               r.metadata["confirmed_on"]), reverse=True)
    for record in linked[:2]:
        if record not in matches:
            matches.append(record)
    return {"scope": resolution.scope, "read_when": instructions, "preferences": preferences,
            "lessons": [answer.describe(record) for record in matches]}


class Answer:
    """Snapshot eligible findings under lock, then inspect files after releasing it."""

    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.pending = []
        self.result = None

    def describe(self, record, full=False):
        item = brief(record, full)
        if item.get("needs_show") or (not full and self.outcomes is None):
            return item
        if full:
            item["limits"] = ("This finding is time-sensitive. Verify it again before use."
                              if item.get("verification_required") else
                              "A source check alone cannot establish that the finding is correct.")
        message = prepare_check(record, self.outcomes)
        if message:
            item.update(message)
        else:
            self.pending.append((item, record.metadata))
        return item

    def render(self, root, workspace):
        for item, meta in self.pending:
            item.update(compare(meta, workspace, root))
        return self.result
