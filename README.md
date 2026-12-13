# Waystone

**Give your coding agents a head start on every task.**

The longer you work on a project, the more you learn about it. A new agent session can still send you back to explaining the same decision, digging up the same workaround, or reminding the agent how you work. Waystone gives developers a local memory that builds with each reviewed lesson. Your agents can draw on the project decisions, personal context, and hard-won lessons that matter to the next task. You spend less time repeating yourself and more time building.

## Why choose Waystone?

- **Carry decisions forward.** Recall why a deployment step changed or how a tricky bug was diagnosed, with a source and confirmation date.
- **Bring the right context into each project.** Waystone uses the request and workspace to infer the project and asks when the evidence is ambiguous. Use `waystone route` with request context to discover the topics available to that task.
- **Choose what your agents remember.** Inspect proposals, approve useful lessons, and correct them as your work changes.
- **Keep your memory local.** Records live in Markdown. SQLite ranks search results and can rebuild its index from those records.

## Get started

Waystone is a Linux CLI. It needs Python 3.11 or newer with SQLite FTS5 support and has no third-party runtime dependencies. From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir -e .
.venv/bin/waystone status
```

The first CLI invocation makes the selected Waystone directory owner-only. Use an existing separate directory with `waystone --root /path/to/data` if you want to try it in an isolated store.

### Save and recall a lesson

Capture a sample proposal and read what Waystone would publish.

```sh
queued=$(printf '%s\n' '{"title":"Check export filenames","lesson":"Check archive filenames before sharing an export.","scope":"development","sources":["example:export-check"]}' | .venv/bin/waystone capture)
event_id=$(printf '%s\n' "$queued" | .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["event_id"])')
.venv/bin/waystone review show "$event_id"
```

When you’re happy with the preview, approve that revision and try a search.

```sh
revision=$(.venv/bin/waystone review show "$event_id" | .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["revision"])')
.venv/bin/waystone review approve "$event_id" --revision "$revision"
.venv/bin/waystone search '"archive filenames"'
```

The result includes the lesson’s record ID and source. For a batch of selected memories, save a one-time Codex app payload to `workspace/imports/codex/` and import it through the same review workflow. See [the Codex payload format](architecture.md#one-time-codex-app-payload) and the [example project catalog](projects.example.toml).

## Project layout

- `workspace/` holds local project settings, stories, logs, and staged imports.
- `store/` holds knowledge, history, proposals, screenshots, and operational state.
- `src/` and `tests/` hold the package and its synthetic tests.

Git tracks the explicitly listed `dummy.txt` files to preserve the folder structure. Local memory, work logs, screenshots, and other runtime files are ignored. See [the architecture](architecture.md) for CLI commands, storage, and recovery.

## Status and contributing

Waystone is in early development. Use synthetic data when evaluating it. For help or bug reports, open a GitHub issue with the command, expected result, and a synthetic example.

Run the test suite before submitting a change.

```sh
python3 -B -m unittest discover -s tests
```

A repository license has yet to be selected.
