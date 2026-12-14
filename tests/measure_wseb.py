"""Compare two finished, single-task Codex sessions using only local usage metadata."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3


def usage(connection, thread_id):
    rows = connection.execute("""
        WITH RECURSIVE participants(id) AS (
            VALUES (?)
            UNION
            SELECT child_thread_id FROM thread_spawn_edges
            JOIN participants ON parent_thread_id = participants.id
        )
        SELECT participants.id, agent_role, model, tokens_used
        FROM participants LEFT JOIN threads USING (id)
    """, (thread_id,))
    counts = Counter()
    models = set()
    for participant, role, model, tokens in rows:
        if not model or not tokens or tokens < 0:
            raise ValueError("Incomplete per-agent usage. Check session IDs and wait for completion.")
        models.add(model)
        counts["parent" if participant == thread_id else role or "other"] += tokens
    if not {"parent", "waystone_writer"}.issubset(counts):
        raise ValueError("The benchmark needs a parent and independent writer.")
    if len(models) != 1:
        raise ValueError("Use the same model for all participants.")
    return {"model": models.pop(), "tokens": dict(counts), "total": counts.total(),
            "retrieval": "specialist_used" if "waystone_retrieval" in counts else "parent_only"}


def compare(connection, before, after):
    if before == after:
        raise ValueError("Choose distinct sessions.")
    first, second = usage(connection, before), usage(connection, after)
    same_prompt = connection.execute("""
        SELECT a.first_user_message = b.first_user_message
        FROM threads a, threads b WHERE a.id = ? AND b.id = ?
    """, (before, after)).fetchone()[0]
    if first["model"] != second["model"] or not same_prompt:
        raise ValueError("Use the same prompt and model for both runs.")
    return {"before": first, "after": second,
            "token_change_percent": round(100 * (second["total"] / first["total"] - 1), 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path, help="Local Codex SQLite state database")
    parser.add_argument("before", help="Completed baseline thread ID")
    parser.add_argument("after", help="Completed comparison thread ID")
    args = parser.parse_args()
    try:
        with closing(sqlite3.connect(args.state.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            print(json.dumps(compare(db, args.before, args.after), indent=2))
    except (ValueError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
