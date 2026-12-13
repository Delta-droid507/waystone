# Waystone

Local memory for agentic engineering that builds knowledge of your work, personal context, and lessons learned over time, helping your agents become more effective with each task.

## Why choose Waystone?

An agent can finish a task and still lose the context that would make the next task easier. Waystone lets you keep the decisions, preferences, and lessons that are worth carrying forward. Each approved entry adds to a searchable record of how you work, what matters in your current situation, and what has already been tried.

- **Build on earlier work.** Find the reasoning and lessons from previous tasks with their sources and confirmation dates.
- **Recall the right context.** Waystone infers the project from the workspace, task, or request and asks when the evidence is ambiguous.
- **Choose what becomes memory.** Review proposals before publication. Correct a record as evidence changes or forget it to prevent recall and reimport.
- **Keep the data local.** Markdown is the source of truth. SQLite provides ranked search and its index can be rebuilt from the stored records.

## Install

Waystone runs on Linux with Python 3.11 or newer and SQLite FTS5. It has no third-party runtime dependencies. From the project root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir -e .
.venv/bin/waystone status
```

The first invocation makes the selected Waystone root owner-only. The installed command can be called by absolute path from another working directory. Use `--root /path/to/waystone-data` before the command to run against an existing separate directory, such as a disposable test store.

## Import and recall a lesson

Save a one-time Codex app payload under `workspace/imports/codex/`. A version 1 payload follows this format:

```json
{
  "version": 1,
  "captured_at": "2026-01-15",
  "entries": [
    {
      "id": "export-check",
      "title": "Check exported filenames",
      "lesson": "Check the names in the exported archive before sharing it.",
      "scope": "development",
      "sources": ["codex:example-thread#message-1"]
    }
  ]
}
```

Use a source reference specific enough to identify the evidence. For project entries, pass useful context such as `"context": {"workspace": "/path/to/project", "repository": "example-project"}`. Copy [the catalog template](projects.example.toml) to `workspace/projects.toml` and register dedicated project roots and names. If a staged entry needs clarification, use the candidate projects in the response and repeat the import with `--confirm entry-id=project-id` once the user answers.

```sh
.venv/bin/waystone import-payload workspace/imports/codex/example.json
.venv/bin/waystone review list
.venv/bin/waystone review show <event-id>
.venv/bin/waystone review approve <event-id> --revision <revision>
.venv/bin/waystone search '"exported filenames"'
.venv/bin/waystone show <record-id>
```

Angle-bracket placeholders stand for the values returned by the previous commands. Local `capture` accepts a single entry on standard input without the payload envelope or entry ID. Use `kind: "after_action"` for a historical review, or supply `record_id` and new evidence for a correction. For a time-sensitive claim, set `time_sensitive` to `true`. Recall flags it for verification against its owning source.

Agents can pass the actual request, workspace, and relevant story or task ID as `--context-json`. A `needs_clarification` response contains the question they should ask before retrying with the user's confirmed project. `--history` includes historical material. `process-queue` retries interrupted work and compacts eligible history. `forget <record-id>` removes the record from recall and prevents known copies from returning.

## Directory layout

| Directory | Contents |
| --- | --- |
| `workspace/` | The project catalog, stories and logs, and staged imports |
| `store/` | Published knowledge, history, proposals, screenshots, and operational state |
| `src/` and `tests/` | Package code and synthetic tests |

Each shared data directory ships with a `README.template.md`. Runtime data is Git-ignored. Run `python3 -B -m unittest discover -s tests` for the CLI tests, or see [the architecture](architecture.md) for storage, recovery, and workflow details.
