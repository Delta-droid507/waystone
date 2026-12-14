# Waystone CLI reference

This reference covers the local Python 0.1.0 CLI in this checkout. `waystone [--root DIRECTORY] COMMAND` uses an existing owner-controlled directory. The default is the editable installation root. See [the parser](../../src/cli.py) for the complete argument definitions.

## Commands

Uppercase arguments denote input values. STATE accepts `backlog`, `active` or `closed`.

| Command | Behavior |
| --- | --- |
| `waystone recall QUERY [--context-json JSON] [--check-sources]` | Return all eligible instruction triggers, current preferences, up to three ranked lessons and up to two additional lessons linked to the supplied work IDs. |
| `waystone explain RECORD_ID [--context-json JSON] [--no-check-sources]` | Return one current finding with its sources, evidence check and limitations. |
| `waystone search QUERY [--context-json JSON] [--history]` | Return ranked matches with record IDs, excerpts, and source references. Infer scope from the request context and ask for clarification when needed. |
| `waystone show RECORD_ID [--context-json JSON] [--history]` | Return one eligible Markdown record using the same scope and history checks as search. |
| `waystone route [--context-json JSON]` | Return the Markdown routes visible in the resolved scope. |
| `waystone import-payload PATH [--confirm ENTRY_ID=PROJECT_ID]` | Validate a staged payload, infer scope per entry, and queue eligible entries for review. Use `--confirm` to resume an entry after the user answers its scope question. |
| `waystone capture` | Read JSON from stdin. Save and assess a live event immediately. Legacy proposals remain manual. |
| `waystone review list` | List candidates awaiting review with their age. |
| `waystone review show EVENT_ID` | Preview the exact candidate text, revision, scope, evidence, and any record it would change. |
| `waystone review approve EVENT_ID --revision REVISION_ID` | Record the user’s approval and publish the revision shown through the single writer. |
| `waystone review renew EVENT_ID` | Extend an undecided candidate’s review window by 30 days from renewal. |
| `waystone review reject EVENT_ID` | Record the review decision and discard the candidate from pending work. |
| `waystone story add TITLE --done-when CONDITION [--context-json JSON]` | Allocate a stable story ID and create a backlog folder. |
| `waystone story show STORY_ID` | Return the story and its tasks from the current folder. |
| `waystone story list [--state STATE] [--context-json JSON]` | List stories in the current scope by folder state. |
| `waystone story move STORY_ID STATE` | Move the whole story folder to `backlog`, `active`, or `closed` by stable ID. |
| `waystone task add STORY_ID TITLE [--evidence REFERENCE]` | Allocate a task ID and create an unchecked task Markdown file. |
| `waystone task complete TASK_ID` | Mark the task's completion checkbox. |
| `waystone log add STORY_ID [--task TASK_ID]` | Read a short work update from standard input and append it to the story log. Use plain text or JSON with `change` and optional `evidence` and `next`. |
| `waystone log tail STORY_ID [--limit N]` | Read the latest three useful events by default. |
| `waystone status` | Report queue health, the number of expired proposals, pending publications, and index status. |
| `waystone rescope RECORD_ID SCOPE` | Move a current topic to an explicitly chosen scope while keeping its ID. Withhold history still assigned to the old scope. |
| `waystone forget RECORD_ID` | Apply a durable revocation and remove the record from Waystone recall and history. |
| `waystone rebuild` | Recreate the SQLite index from eligible Markdown. |
| `waystone process-queue` | Run up to 20 due events in age order. Manual runs include isolated events and force history maintenance. |
| `waystone process-queue --worker` | Skip a busy lock, respect retry times and isolate exhausted events. Run maintenance when due. |
| `waystone mode automatic` | Start a new automatic publication period if currently in review-only mode. |
| `waystone mode review-only` | Stop new automatic commits. Previously written Markdown can finish recovery. Default for a new store. |
| `waystone resolve EVENT PROJECT` | Apply an explicit project confirmation to an unresolved event and reassess. |
| `waystone report missed` or `waystone report wrong` | Increment a missed lesson or incorrect publication count. |
| `waystone integration` | Return the two agent definitions, hooks and user units as JSON strings bound to this root. |
| `waystone checkpoint` | Read a Codex hook payload from stdin. A prompt hook returns the turn reference for a writer assessment. |
| `waystone signal TURN_REF [--skip REASON]` | Inspect an observed turn or record why the writer found no lesson. See `waystone signal --help` for reasons. |

Machine-readable responses go to standard output as JSON. Operational errors go to standard error with a nonzero exit status. A successful search with zero matches returns an empty result list. A `needs_clarification` response includes a question and any candidate project IDs. Search, show, and route take optional request context as JSON with the request text, workspace path, and story or task ID when known. After the user answers a clarification, pass the confirmed project ID in that request’s context. Waystone reports skipped files on standard error and continues with readable data. Forget returns `cleanup_incomplete` with the affected paths when it records the revocation but cannot verify that all physical copies were cleaned up.

## Compact recall and evidence checks

Run `waystone recall 'token efficiency' --check-sources` from the original workspace. Set `request` in the context when the keywords alone would omit project information. The agent integration supplies the original request. A scope conflict returns the usual clarification before any evidence check.

- Open applicable `read_when` instruction IDs with `show`. Apply relevant preferences, including choices that the request does not repeat. The remaining lessons are advisory.
- Recall considers the first 64 distinct terms after filtering common English filler words. It uses English stemming and prefers matches containing all terms. If there are none it ranks partial matches. Use `search` for literal phrases or history and `route` for the full catalog.
- A finding includes its sources and confirmation date. If the body exceeds 800 characters or the references exceed 512 characters in total, `needs_show` replaces the body and sources. Open that record before using it. Use `show` for a correction's revision.
- `explain` checks eligible published local sources by default. Relative paths resolve from the working directory. Use `--no-check-sources` for a stored view. A current publication receipt must match the topic revision before files are read. Checks use the same local ownership, size and literal anchor rules as capture. They run outside the store lock, run no source commands and return no file contents.
- `checks` distinguishes a match, changed contents, a missing anchor and an unverified source. For older topics with a single combined fingerprint, `present` confirms readability and the anchor only. A mismatch cannot identify which of several original files changed. Check `evidence`, `verification_required` and `next_check` before using the finding. A matching file cannot prove the interpretation or establish that a time-sensitive finding is still true.

## One-time Codex app payload

The app produces a versioned JSON file containing the selected entries. Include a capture date and an entry list. Each entry supplies an ID unique within the payload, a title, proposed lesson, source references, and project evidence when available, such as a workspace path or repository name. Record scope hints as evidence for Waystone to evaluate. The user can review the payload before it is saved.

Save the file under `workspace/imports/codex/` and import it with the local CLI. Waystone validates it, infers scope per entry, asks the user about ambiguous entries, and sends eligible proposals to the normal review queue. An import receipt records the first resolved scope for an unchanged entry before queueing it. Reimporting the same entry, even under a different filename or after a catalog change, keeps that scope. Use `rescope` to change a published record explicitly. Publication requires the user’s approval in Waystone. The handoff consists of the payload file. Waystone handles import and review through its local CLI.

Payload fields use `version` (currently `1`), `captured_at` (`YYYY-MM-DD`), and `entries`. Entry fields are `id`, `title`, `lesson`, and `sources`. Optional fields include `scope`, `context`, `kind`, `group`, `time_sensitive`, `story_id`, `task_id`, `record_id`, and `new_status`. Context can provide the request text in `request`, a canonical workspace in `workspace`, a repository or known alias in `repository`, and a list of `evidence_paths`. After-action reviews use `kind: "after_action"` and live in history. A correction targets an existing lesson and proposes a new revision with new evidence.

## Live capture

All events need a single-line `title`, a nonempty `lesson` and an array of `sources`. Including any of the three live fields requires all three. Omitting all three selects manual review. The [tutorial](tutorial.md) supplies a runnable example.

| Field | Contract |
| --- | --- |
| `source_event_id` | Stable opaque string per lesson, at most 256 characters. Reuse it for retries. Waystone derives the event ID from it. |
| `observed_at` | ISO 8601 timestamp with UTC offset. |
| `evidence_type` | `verified_outcome` or `owning_source` for local verification. `user_statement` attributes a preference or a user-reported claim. `routine`, `one_off`, `speculation` and `no_lesson` produce counts. |
| `sources` | Up to 16 single-line references of at most 512 characters each. Use local paths relative to the original workspace or absolute paths. An optional literal fragment after `#` must occur in the file. The local verifier checks ownership, a 4,000,000-byte limit and file identity. It cannot infer whether the text proves the conclusion. |
| `kind` | Defaults to `lesson`. Advisory kinds include `fact`, `technique`, `procedure`, `correction` and `decision`. Use `after_action` for recent history and optional `group` for its route. Authority changes need human review. |
| `scope`, `context` | Shared `general`, `personal`, `development` or `projects/ID`. Context can supply `workspace`, `request`, `repository`, `project_required` and `evidence_paths`. The catalog and tracked work constrain project assignment. |
| `signal_id`, `user_prompt` | Pass the hook's turn reference as `signal_id` to record assessment. For `user_statement`, pass the exact observed user message as `user_prompt` on stdin. The CLI replaces supplied sources with the verified opaque turn reference. |
| `story_id`, `task_id` | Optional related work IDs. Both must identify the same story when supplied. |
| `time_sensitive` | Optional boolean. True adds `verification_required` on recall. |
| `record_id`, `expected_revision` | Required together for automatic corrections. Use the record revision from `show`. Optional `new_status` takes `current`, `retired` or `superseded`. An explicit distinct `follow_up` on a status change nominates a review item. |

The response includes `event_id`, `status`, `disposition`, `reason` and `scope`. An unresolved item has null scope and status `needs_clarification`. A successful publication includes `record_id` and `record_revision`. The separate candidate `revision` identifies the proposal for review. A saved event with reason `publication_failed` remains retryable.

## Status and checkpoints

`status` exposes mode, last successful drain, pause state, oldest outstanding timestamp, failure reasons, per-event attempts and recent publication receipts. Reading status consumes one-time notices. The optional `feedback` counters record observed mistakes.

The prompt hook records the turn reference, workspace scope and a fingerprint of the user text for attribution. It hands each observed turn to the writer for semantic assessment. The writer can capture verified local findings, preferences and attributed user reports. For user reports, use the original workspace and structured project context to select scope. Mentioning a project in passing does not assign a report to it. Several distinct findings can share a turn. An assessment can also record a specific reason to skip. The hook discards prompt and response text. Capture persists only the reusable finding and evidence references.

`status` reports pending assessments, turns that ended without assessment and expired entries evicted from the bounded tracker. A wholly absent turn cannot be detected. Capture remains best effort when hooks or agents are unavailable. A verified turn reference attributes a statement to the user. Technical claims remain user reports until independently checked.

## Work logging

Write all work updates to the matching story folder’s `log.md`, for example `workspace/work/active/u1/log.md`, including when Codex works on Waystone itself. Include the composite task ID on task-level entries. Use a story-level entry for changes that affect the whole story. Write one short entry after a meaningful work step, such as a decision, a verified outcome, a blocker, or a task finishing. Record **what changed**, an evidence reference where available, and **what comes next** if action is pending. The CLI supplies the timestamp and task ID. Story moves add their own log entry.

```text
- YYYY-MM-DD | u1-t2 | Verified the export | evidence store/screenshots/FILE.png | next review the result
```

On resume, read the story, the current task, and the last three log entries. Read older entries or linked evidence when needed. Keep progress in the work log and queue a source-linked learning candidate only when the work yields a reusable lesson.

## Project catalog

The optional `workspace/projects.toml` holds an array of projects. Each entry requires a unique `id`. The name defaults to that ID. The optional alias and root lists default to empty. Roots are absolute paths and must be unique. For example, a dedicated checkout could have this entry.

```toml
[[projects]]
id = "orchid"
name = "Orchid"
aliases = ["orchid-app"]
roots = ["/home/example/dev/orchid"]
```
