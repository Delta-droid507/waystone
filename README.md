# Waystone

## 1. Why Waystone?

**Give your coding agents a head start on every task.**

You’ve already worked out why the deployment needs that extra check, how to reproduce the bug, and which constraints matter this week. Waystone helps you carry that context into the next agent session. It builds a searchable record of your work, personal context, and lessons learned, one reviewed entry at a time. As that knowledge grows, your agents can pick up where you left off with less repeated explanation and investigation.

### How it works

1. **Capture** a lesson as a proposal. You can enter it directly or import selected memories from a one-time Codex app payload.
2. **Review** the wording, source, and scope before you approve a revision.
3. **Recall** the published lesson in a later task. Waystone ranks matches and returns their sources and confirmation dates.

### Why choose it?

- **Project-aware recall.** Waystone uses the request and workspace to infer the project and asks when the evidence is ambiguous.
- **You decide what becomes memory.** Review proposals before they’re published and correct a lesson when the evidence changes.
- **Local, readable storage.** Markdown holds the records. SQLite ranks matches and can rebuild its index from those records.

## 2. Setup

Waystone runs on Linux with Python 3.11 or newer and SQLite FTS5. It has no third-party runtime dependencies. From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir -e .
```

The first CLI invocation makes the selected Waystone directory owner-only. Waystone is in early development, so use a separate store and synthetic data for your first run.

### Try it with a sample lesson

Run both blocks in the same shell from the repository root. The first block creates a disposable store, captures a sample lesson, and shows the proposal.

```sh
demo_dir=$(mktemp -d)
waystone_demo() { .venv/bin/waystone --root "$demo_dir" "$@"; }

queued=$(printf '%s\n' '{"title":"Check export filenames","lesson":"Check archive filenames before sharing an export.","scope":"development","sources":["example:export-check"]}' | waystone_demo capture)
event_id=$(printf '%s\n' "$queued" | .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["event_id"])')
waystone_demo review show "$event_id"
```

When you’re happy with the preview, approve that revision and search for the lesson.

```sh
revision=$(waystone_demo review show "$event_id" | .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["revision"])')
waystone_demo review approve "$event_id" --revision "$revision"
waystone_demo search '"archive filenames"'
```

The result includes the lesson’s record ID and source. To import selected Codex memories, see [the payload format](architecture.md#one-time-codex-app-payload). To configure project scope, start with the [example project catalog](projects.example.toml) and save your copy as `workspace/projects.toml`.

## 3. Guide to the file structure

| Path | What goes there |
| --- | --- |
| `workspace/projects.toml` | Your project names, aliases, and workspace roots. |
| `workspace/imports/` | Staged memory files, including one-time Codex payloads under `codex/`. |
| `workspace/work/` | Local stories, tasks, and work logs grouped by backlog, active, or closed. |
| `store/knowledge/` | Published Markdown, shared routes, and historical reviews. |
| `store/queue/` | Proposals awaiting review or publication. |
| `store/state/` | The SQLite search index, revocations, and processing state. |
| `store/screenshots/` | Local screenshots. |
| `src/waystone/` | The Python CLI and memory implementation. |
| `tests/` | Tests and synthetic data. Run `python3 -B -m unittest discover -s tests` from the repository root. |
| [`docs/engineering/`](docs/engineering/) | Architecture notes, design decisions, and the development backlog. |

Under `workspace/` and `store/`, Git allows only the designated `dummy.txt` files that preserve the directory layout. For CLI reference, storage design, and recovery behavior, see [the architecture](architecture.md).
