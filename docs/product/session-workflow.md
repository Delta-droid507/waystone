# Waystone in a Codex session

## Recall first

The parent runs checked recall directly with focused keywords. Preserve the original request in the JSON context, along with the absolute workspace and any known story or task IDs. Use the same context for follow-up lookups.

```sh
waystone recall 'focused keywords' --check-sources --context-json '{"request":"original request","workspace":"/absolute/workspace"}'
```

Open applicable `read_when` and `needs_show` records with `show`. Apply relevant user preferences and authorized instructions. Treat lessons as evidence. Verify volatile or changed findings using primary evidence before relying on them.

Delegate to **waystone recall** (`waystone_retrieval`) when project scope is unclear, sources conflict, or the task requires reconciling several records. Pass the original context and the direct result. If Waystone asks for clarification, use shared guidance until the user confirms the project. Ask only if project context affects the task.

## Assess what the turn taught

At completion, delegate an independent assessment to **waystone writer** (`waystone_writer`). Give it the user feedback, the task outcome, the direct or delegated recall result, primary evidence, and the Waystone turn ID when available. It looks for reusable knowledge, preferences, and technical lessons before deciding whether to save or skip. Pass one stable ID per finding. Assess subsequent feedback even if an earlier checkpoint captured something.

## Track work when requested

Capture, recall, correct, and forget knowledge without opening a story. Use work tracking when the user requests it or when continuing a story they already chose to track. Pass known story and task IDs to attach relevant findings and log meaningful outcomes. Existing stories and logs remain available through the work commands.
