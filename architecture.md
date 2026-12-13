# Waystone architecture

Waystone is a standalone local memory store. Its Python package, virtual environment, Markdown records, rebuildable SQLite FTS5 index, and operational state live under the Waystone project root. All Waystone writes stay under that root. Markdown is the source of truth. Start small and improve the product through practical cases from the user’s work. [OpenClaw memory design](https://docs.openclaw.ai/concepts/memory) · [SQLite FTS5](https://sqlite.org/fts5.html)

## 1. Stage selected memory

- For the Codex app, generate a one-time JSON payload of the selected memories. Save it under `workspace/imports/codex/` if the app can write to Waystone. Otherwise hand off the same payload for a local save. This file is the full Codex app handoff. Waystone reads and processes it locally.
- If the user selects additional source material, read it as evidence and stage only the intended entries. Preserve source references in the staged payload. Treat source stores and application settings as outside the Waystone write boundary.
- Deduplicate staged entries across sources. Record source, capture date, fingerprint, inferred or confirmed scope, and disposition in the migration manifest. Review imports and clear temporary staging after the user signs off and it is no longer needed.
- Keep Waystone screenshots under `store/screenshots/`. Any desktop shortcut changes, screenshot tool reconfiguration, or removal of old capture folders are separate maintenance work.

## 2. Build the knowledge router and history tiers

- Start at `store/knowledge/routes.md` and use short **Read when** routes to current topics and after-action review groups. Link a single review from each relevant group. Make **Development** a top-level category. Add Linux Mint, Cinnamon, and Nemo as Development topics when the work produces relevant records. Check the route links and confirm their behavior on subsequent real tasks.
- Keep the user’s store owner-only. Resolve project scope inside Waystone for each request and imported entry using the rules below.
- Keep current facts, preferences, and procedures in `store/knowledge/topics/`. Give each record a stable ID, scope, source references, confirmation date, and status. Retain 30 days of detailed Waystone history, including after-action reviews and status transitions. Condense older history into monthly summaries by scope with source links and record IDs. Keep those summaries until forgotten. An active item stays current while its evidence still supports it. Ordinary recall uses current knowledge, and historical lookups label results with their dates and status.
- Apply owner, project scope, status, and revocation checks to FTS, `show`, routed links, and the Markdown fallback. Return the best five relevant results with their source and confirmation date. Mark time-sensitive claims with `verification_required` in recall so the caller rechecks the owning source before relying on them. Resolve `forget` across active records, queued items, staging, and historical summaries. Track a lesson and its revisions by their linked record IDs. Track known copies with hashes that combine the lesson text and normalized source reference. The revocation marker stores IDs and hashes without lesson text. Independent lessons can cite the same source. Regenerate a monthly summary from its surviving members and remove the summary when no members survive. Apply the same member checks when reading a restored summary. Genuinely new evidence may produce a proposal for the same lesson, with manual approval required before publication. This release uses short-lived operation journals for recovery and creates no periodic backups. Applying revocations before recall and rebuild prevents externally restored Markdown from reappearing.

### Proposed starting structure

```text
waystone/
├── pyproject.toml                          # Python package and CLI entry point
├── src/waystone/                           # CLI, retrieval, and queue processing
│   └── cli.py
├── .venv/bin/waystone                      # Installed command
├── projects.example.toml                  # Shareable project catalog template
├── workspace/                             # Files the user works with directly
│   ├── projects.toml                      # Local project names, aliases, and roots
│   ├── imports/codex/                     # Temporary import payloads
│   └── work/                              # Stories and work logs
│       ├── backlog/<story-id>/
│       ├── active/<story-id>/
│       └── closed/<story-id>/
└── store/                                 # Waystone-managed memory and state
    ├── knowledge/
    │   ├── routes.md                      # Read when routes
    │   ├── topics/<scope>/<record-id>.md  # Current knowledge
    │   └── history/
    │       ├── groups/<scope>/<group>.md
    │       ├── recent/<scope>/<event-id>.md
    │       └── monthly/<scope>/<YYYY-MM>.md
    ├── screenshots/                      # Local captures
    ├── queue/<event-id>.json              # Pending learning candidates
    └── state/
        ├── search.sqlite3                 # Rebuildable full-text index
        └── revocations.jsonl              # Durable forget markers
```

- Waystone generates the local `store/knowledge/routes.md` from published topics and history groups. Add the topic from the first relevant Development case. Add project pages, personal preferences, history groups, and monthly summaries as work calls for them. The file names in the tree are examples of where those records would go.
- Keep one current copy of each fact or preference under `topics/`. Use the same scope in topic paths and history paths, such as `development`, `personal`, or `projects/<project-id>`. History groups link by stable event ID so a review remains traceable after it moves into a monthly summary.
- Build the search index from eligible knowledge records. Keep pending candidates, migration material, and screenshots outside routine recall. Preserve revocation markers when rebuilding the index.

### Shareable files and local data

Use `workspace/` for the project catalog, stories, work logs, and imports. Use `store/` for published knowledge, proposals, screenshots, and operational state managed by Waystone. Source code, tests, and product documentation live at the project level.

Version source code, documentation, synthetic test fixtures, and the explicit folder placeholders. Each fixed data directory has a file called `dummy.txt` so Git preserves the folder. Git ignores the live project catalog, virtual environment, screenshots, memory, history, work logs, queue, index, state, and import staging. Keep runtime writes inside those local paths and keep dummy files free of live data. Git shares only the listed dummy files under `workspace/` and `store/`.

### Knowledge routing and project scope

`store/knowledge/routes.md` lists shared topic labels and stable record IDs. Run `waystone route` with request context to include project titles and history links after scope is resolved. Open records through `waystone show` so routed recall uses the same eligibility checks as search and history.

1. Waystone uses a local `workspace/projects.toml` catalog of known project IDs, names, aliases, and dedicated workspace or repository roots. Start from `projects.example.toml`. It looks at the current request or payload entry, its task or story context if available, and canonical workspace or evidence paths. Use the most specific dedicated root. Keep shared workspaces unmapped. A unique project alias or repository reference counts when it identifies the subject of the work. An incidental mention or quoted reference alone supplies insufficient evidence.
2. Infer a single project when the relevant evidence agrees. A mapped workspace can supply the scope for a short follow-up. Clearly general, personal, or shared Development requests use their relevant non-project scope and need no clarification. Resolve each imported entry independently so a mixed payload can contain several projects.
3. When a project matters and the evidence is missing, conflicting, or points to multiple projects, return `needs_clarification` with a short question and any plausible project names. Surface that question to the user. Hold the affected import entry in staging and leave project recall pending until the user answers. Continue unrelated entries. A confirmed answer applies to the request or entry in question.
4. Apply the resolved scope to search, direct record lookup, routed links, history, and Markdown fallback. A record ID alone supplies no scope. Record the evidence used to assign an imported entry’s scope, including a user confirmation when applicable. This policy governs Waystone recall within the user’s local account. OS permissions govern direct file access.

### FTS5 search

- Build one SQLite index at `store/state/search.sqlite3`. Project each published Markdown record into a `memory_records` table with a stable record ID, scope, status, history tier, source path, and confirmation date. Use the same SQLite row ID in the `memory_fts` FTS5 table. Index the record title and body with the `unicode61` tokenizer. Keep metadata available for ordinary SQL filters.
- Build a literal, escaped FTS5 expression from words and quoted phrases, then bind it as a `MATCH` parameter. A query such as `"Linux Mint" screenshots` requires the phrase and the word. Filter by allowed scopes and by the requested tier in SQL. Routine search uses current topics. `--history` includes recent records and monthly summaries with dates and status in the result. Codex can try related keywords if an initial search comes back empty.
- Order matches by `bm25(memory_fts)` ascending and use `snippet()` for an excerpt. Check the source revision, record status, scope, and forget markers before returning each result. A stale index row supplies no excerpt. Continue through ranked matches until there are five eligible results or the matches run out. `show` resolves the record ID to its Markdown source.
- Record Markdown starts with a single JSON metadata comment, a level-one title, and a body. Accept valid direct edits to titles and bodies. Detect changed revisions before recall and use the scoped Markdown fallback for affected records while the index catches up. Use Waystone’s commands to change scope or forget a record. The single writer builds replacement metadata and FTS rows together on publication and swaps in the finished index. Recall uses an in-memory FTS index over eligible Markdown when the on-disk index is stale or unavailable. Serialize review decisions, publication, forget, compaction, and rebuild. Record unfinished work durably so a retry can finish an index update after a Markdown write. `rebuild` recreates the index from eligible Markdown, applies current revocations, and replaces the old index after the new one is complete. [SQLite FTS5](https://sqlite.org/fts5.html)

### Python CLI

Install the Python package into the Waystone folder’s `.venv`. The `pyproject.toml` entry point below generates `.venv/bin/waystone`. In `src/waystone/cli.py`, use `argparse` to dispatch subcommands and Python’s `sqlite3` module to open the index. Resolve the data root independently of the shell’s current directory and keep writes within that root. [Python packaging entry points](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/#creating-executable-scripts) · [Python sqlite3](https://docs.python.org/3/library/sqlite3.html)

```toml
[project.scripts]
waystone = "waystone.cli:main"
```

| Command | Behavior |
| --- | --- |
| `waystone search <query> [--context-json <json>] [--history]` | Return ranked matches with record IDs, excerpts, and source references. Infer scope from the request context and ask for clarification when needed. |
| `waystone show <record-id> [--context-json <json>] [--history]` | Return one eligible Markdown record using the same scope and history checks as search. |
| `waystone route [--context-json <json>]` | Return the Markdown routes visible in the resolved scope. |
| `waystone import-payload <path> [--confirm <entry-id>=<project-id>]` | Validate a staged payload, infer scope per entry, and queue eligible entries for review. Use `--confirm` to resume an entry after the user answers its scope question. |
| `waystone capture` | Read a candidate JSON object from standard input and acknowledge it after it has been saved to the queue. |
| `waystone review list` | List candidates awaiting review with their age. |
| `waystone review show <event-id>` | Preview the exact candidate text, revision, scope, evidence, and any record it would change. |
| `waystone review approve <event-id> --revision <revision-id>` | Record the user’s approval and publish the revision shown through the single writer. |
| `waystone review renew <event-id>` | Extend an undecided candidate’s review window by 30 days from renewal. |
| `waystone review reject <event-id>` | Record the review decision and discard the candidate from pending work. |
| `waystone story add <title> --done-when <condition> [--context-json <json>]` | Allocate a stable story ID and create a backlog folder. |
| `waystone story show <story-id>` | Return the story and its tasks from the current folder. |
| `waystone story list [--state <backlog\|active\|closed>] [--context-json <json>]` | List stories in the current scope by folder state. |
| `waystone story move <story-id> <state>` | Move the whole story folder to `backlog`, `active`, or `closed` by stable ID. |
| `waystone task add <story-id> <title> [--evidence <reference>]` | Allocate a task ID and create an unchecked task Markdown file. |
| `waystone task complete <task-id>` | Mark the task's completion checkbox. |
| `waystone log add <story-id> [--task <task-id>]` | Read a short work update from standard input and append it to the story log. Use plain text or JSON with `change` and optional `evidence` and `next`. |
| `waystone log tail <story-id> [--limit <n>]` | Read the latest three useful events by default. |
| `waystone status` | Report queue health, the number of expired proposals, pending publications, and index status. |
| `waystone rescope <record-id> <scope>` | Move a current topic to an explicitly chosen scope while keeping its ID. Withhold history still assigned to the old scope. |
| `waystone forget <record-id>` | Apply a durable revocation and remove the record from Waystone recall and history. |
| `waystone rebuild` | Recreate the SQLite index from eligible Markdown. |
| `waystone process-queue` | Retry pending work through the single writer. |

Machine-readable responses go to standard output as JSON. Operational errors go to standard error with a nonzero exit status. A successful search with zero matches returns an empty result list. A `needs_clarification` response includes a question and any candidate project IDs. Search, show, and route take optional request context as JSON with the request text, workspace path, and story or task ID when known. After the user answers a clarification, pass the confirmed project ID in that request’s context. Waystone reports skipped files on standard error and continues with readable data. Forget returns `cleanup_incomplete` with the affected paths when it records the revocation but cannot verify that all physical copies were cleaned up.

### One-time Codex app payload

The app produces a versioned JSON file containing the selected entries. Include a capture date and an entry list. Each entry supplies an ID unique within the payload, a title, proposed lesson, source references, and project evidence when available, such as a workspace path or repository name. Record scope hints as evidence for Waystone to evaluate. The user can review the payload before it is saved.

Save the file under `workspace/imports/codex/` and import it with the local CLI. Waystone validates it, infers scope per entry, asks the user about ambiguous entries, and sends eligible proposals to the normal review queue. An import receipt records the first resolved scope for an unchanged entry before queueing it. Reimporting the same entry, even under a different filename or after a catalog change, keeps that scope. Use `rescope` to change a published record explicitly. Publication requires the user’s approval in Waystone. The handoff consists of the payload file. Waystone handles import and review through its local CLI.

Payload fields use `version` (currently `1`), `captured_at` (`YYYY-MM-DD`), and `entries`. Entry fields are `id`, `title`, `lesson`, and `sources`. Optional fields include `scope`, `context`, `kind`, `group`, `time_sensitive`, `story_id`, `task_id`, `record_id`, and `new_status`. Context can provide the request text in `request`, a canonical workspace in `workspace`, a repository or known alias in `repository`, and a list of `evidence_paths`. After-action reviews use `kind: "after_action"` and live in history. A correction targets an existing lesson and proposes a new revision with new evidence.

### Candidate queue

The queue is the inbox for proposed lessons. Waystone tracks a separate task when a request introduces a bounded outcome in a distinct domain. Follow-ups and corrections that pursue the same outcome stay with the existing task. Link each candidate to its task and create an inbox entry when the work produces something worth learning. Keep the story and task IDs with the candidate when it came from tracked work. Include the relevant evidence references.

1. **Capture.** If the user says, “From now on, use bullets for project updates,” submit that proposed preference through `waystone capture`. Waystone saves it as `store/queue/<event-id>.json` with its proposed scope, kind, and a reference to the message. It acknowledges capture after the file has been saved.
2. **Decide.** Waystone checks the candidate’s scope, evidence, and publication rules. Eligible candidates wait for review. The user uses the review commands to see the exact wording, scope, evidence, and effect on any current record. Undecided proposals expire after 30 days unless renewed. Clear the expired text and retain a count in status. Approved entries awaiting processing stay available for retry.
3. **Publish or reject.** The single writer checks that the approval still matches the candidate revision shown and that no newer evidence or direct edit has invalidated it. Send changed proposals back to review. Save an approved lesson in Markdown and update the search index. Report approval pending publication and successful publication as distinct states, with the published record ID on success. Review and publication honor recorded terminal decisions and revocations even when stale queue files remain. The writer clears queue entries after their outcomes are durable. Routine search sees published knowledge.
4. **Resume.** If processing is interrupted, the next `process-queue` run picks up unfinished work. The event ID lets the writer resume the same publication, including a missing index update, without creating a duplicate lesson. A later correction waits for any incomplete publication of that record. Processing can continue for other records.

### Folder-based Kanban

A user story describes a bounded outcome with a clear completion condition. Its tasks are the smaller units of work needed to deliver it. Codex links follow-ups to the same task while the outcome stays the same. A separate bounded request becomes another task in that story if it serves the same outcome, or a new story if it has a completion condition of its own.

```text
workspace/work/<backlog|active|closed>/<story-id>/
├── story.md               # Outcome, scope, and completion condition
├── tasks/<task-id>.md     # Bounded task, checkbox status, and evidence links
└── log.md                 # Short record of meaningful work
```

The parent folder is the story state. A new story is written in a temporary directory and appears in `backlog` once complete. It moves to `active` when picked up, and moves to `closed` as its archive after its completion condition is met. A task stays with its story and is marked complete in its own file. `waystone story move` renames the entire folder in one operation without overwriting an existing story. Reopening moves the same folder back to `active`. Allocate story IDs globally as `u1`, `u2`, and so on. Allocate task IDs within each story as `u1-t1`, `u1-t2`, `u2-t1`, and so on. Persist the next numbers under `store/state/` and allocate them through the single writer. Keep numbers increasing across moves, reopenings, and deletions. Store links by story and task ID so they resolve after moves.

### Work logging

Write all work updates to the matching story folder’s `log.md`, for example `workspace/work/active/u1/log.md`, including when Codex works on Waystone itself. Include the composite task ID on task-level entries. Use a story-level entry for changes that affect the whole story. Write one short entry after a meaningful work step, such as a decision, a verified outcome, a blocker, or a task finishing. Record **what changed**, an evidence reference where available, and **what comes next** if action is pending. The CLI supplies the timestamp and task ID. Story moves add their own log entry.

```text
- YYYY-MM-DD | u1-t2 | Verified the export | evidence store/screenshots/<file>.png | next review the result
```

On resume, read the story, the current task, and the last three log entries. Read older entries or linked evidence when needed. Keep progress in the work log and queue a source-linked learning candidate only when the work yields a reusable lesson.

## 3. Learn from real work

- Start in proposals-only mode on actual Development work and selected source material. Capture a short after-action review when a durable correction, verified finding, or surprising outcome could help later. Save what happened, the consequence, the evidence, and what to do next time. Submit it through Waystone’s local capture command.
- Keep trusted instructions authoritative and require attributable user evidence for preferences or a reproducible check or owning source for facts. Validate scope, provenance, and embedded instructions before publishing. Report repeated processing failures in Waystone status and keep queued records for retry. Where scope or revocation checks fail, suspend the affected recall until the state is trustworthy.

- Use `current`, `superseded`, and `retired` for knowledge status. A single well-supported new interaction in the same scope can justify a durable change. Keep an exception scoped to its circumstances. When a status actually changes, record the old and new states, what changed, and the new evidence. Use the transition to nominate a lesson about what to do differently next time. Process each transition once and send its candidate through the ordinary publication rules. Reusing an entry or summarizing old history supplies no fresh evidence for a new transition. A forget event retains only the revocation information needed to prevent the content from returning. [Reflexion](https://proceedings.neurips.cc/paper/2023/hash/1b44b878bb782e6954cd888628510e90-Abstract-Conference.html)

## 4. Verify the pilot and improve incrementally

- Import the one-time Codex app payload and follow one selected Development lesson through scope inference, review, approval, and sourced recall from a fresh Waystone invocation.
- Verify that a clearly identified project is inferred, a genuinely general request proceeds without a question, and an ambiguous project prompts the user before project recall or publication. Verify that a shared workspace and an incidental project mention do not assign scope.
- Verify duplicate imports, corrections, and forget requests against local recall. Add consolidation, status changes, and recovery as those workflows arise. After a meaningful case, note which useful lessons were missed, which records were successfully reused, and which proposals were wrong. Use those observations to decide what to improve next.
