# Try automatic publication

You will publish a small lesson, find it from another process and inspect its source. Start at the repository root after [installing Waystone](../../README.md#install). Use the same Bash shell throughout. All writes in this exercise go to a new temporary store.

## Create a store

```sh
demo_dir=$(mktemp -d)
waystone_demo() { .venv/bin/waystone --root "$demo_dir" "$@"; }
waystone_demo mode automatic
```

The response shows `automatic` and the cutover time. If the executable is missing, complete the installation before continuing.

## Capture a verified finding

The installed CLI has a function called `default_root`. Check the source, then submit that reference as evidence.

```sh
grep 'def default_root' src/cli.py
waystone_demo capture <<EOF
{
  "title": "Finding the editable installation",
  "lesson": "The CLI uses the package location and pyproject.toml to locate the installation root.",
  "scope": "development",
  "sources": ["src/cli.py#default_root"],
  "source_event_id": "tutorial/1/root",
  "observed_at": "$(date -Is)",
  "evidence_type": "verified_outcome"
}
EOF
```

Look for `published`, `verified_outcome` and a record ID. If you see `pending`, check that your user owns the checkout and the source path resolves from your current directory. Start again with a fresh temporary store after correcting the path.

## Find the lesson

```sh
waystone_demo search '"installation root"'
waystone_demo status
```

The search finds one lesson with the same record ID and source. Status shows a current index and zero queued events. You can discard the temporary directory printed by `printf '%s\n' "$demo_dir"` when you finish. See [how the writer recovers](architecture.md#candidate-queue) for what happens if a process exits early.
