# How Waystone remembers a lesson

Waystone keeps the knowledge a later task can use in Markdown. The queue holds work in progress. A local SQLite FTS5 index ranks the visible records. Rebuilding the index requires only the eligible Markdown and the current revocations.

## Two dedicated Codex agents

The parent sends the original request, workspace and known work IDs to `waystone_retrieval` at task start. This agent follows the router and returns scoped evidence, explicit instructions and any open scope question. At verified checkpoints and the end of the turn, `waystone_writer` checks the owning source, decides whether the next agent would act differently and submits distinct lessons through the CLI. The parent supplies a stable ID for each finding and owns the work log. Neither agent delegates again. See [the agent decision](../adr/0002-dedicated-agents.md).

A prompt hook registers every observed user turn for assessment. It supplies the turn reference and keeps a fingerprint for attributing user statements. The writer interprets the interaction in context, assesses whether a correction or observation can help a future task, and captures it or records a reason to skip. Completion and interruption hooks let Waystone count turns that ended without assessment. Capture remains best effort when a host omits hooks or a writer fails to identify a lesson.

## Candidate queue

The CLI gathers local evidence before taking the store lock. It saves a new live event as `queued`, then asks the policy for a decision. A policy decision is bound to the candidate revision, evidence fingerprint, scope, target revision and policy version. The activation timestamp prevents an old decision from crossing a later cutover. Imports and existing proposals keep their review path.

A verified advisory lesson becomes `auto_pending_publication`. A user approval produces `approved_pending_publication`. Both paths reach the same writer. Uncertain evidence and changes to instructions or permissions remain `pending`. Conflicting project evidence produces a restricted `unresolved` item. Undecided items expire after 30 days unless renewed. See [the command reference](reference.md) for all operations.

The writer checks terminal outcomes and revocations before committing. A correction targets the revision returned by `show`. It snapshots the previous record under a deterministic event ID, replaces Markdown atomically, regenerates history groups and routes, refreshes the index and persists the receipt before unlinking the queue file. If the event already appears in Markdown, a retry completes the downstream steps. The receipt marks the end of recovery. The [publication decision](../adr/0001-local-publication.md) explains the recovery boundary.

The installed user timer starts a short-lived service at login and twice per minute. A busy writer defers the worker until the next run. Each invocation processes at most 20 due events and releases the lock. The worker separates its daily history maintenance from ordinary drains. A manual drain also runs maintenance. Neither requires a model or a running Codex session.

## Storage and history

The editable Python package maps `waystone` to [src/](../../src/). The CLI discovers the store from its installed module and [pyproject.toml](../../pyproject.toml). An explicit `--root` takes precedence. See [the package mapping decision](../adr/0003-flat-source.md). The diagram shows the main directories.

```text
waystone/
├── pyproject.toml                          # Python package and CLI entry point
├── src/                                    # CLI, retrieval, and queue processing
│   └── cli.py
├── .venv/bin/waystone                      # Installed command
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
    ├── queue/<event-id>.json              # Saved events and review exceptions
    └── state/
        ├── search.sqlite3                 # Rebuildable full-text index
        └── revocations.jsonl              # Durable forget markers
```

- Waystone generates the local `store/knowledge/routes.md` from published topics and history groups. The file names in the tree are examples of where those records would go.
- Keep one current copy of each fact or preference under `topics/`. Use the same scope in topic paths and history paths, such as `development`, `personal`, or `projects/ID`. History groups link by stable event ID so a review remains traceable after it moves into a monthly summary.
- Build the search index from eligible knowledge records. Keep pending candidates, migration material, and screenshots outside routine recall. Preserve revocation markers when rebuilding the index.

### Shareable files and local data

Use `workspace/` for the project catalog, stories, work logs, and imports. Use `store/` for published knowledge, proposals, screenshots, and operational state managed by Waystone. Source code, tests, and product documentation live at the project level.

Version source code, documentation, synthetic test fixtures, and the explicit folder placeholders. Each fixed data directory has a file called `dummy.txt` so Git preserves the folder. Git ignores the live project catalog, virtual environment, screenshots, memory, history, work logs, queue, index, state, and import staging. Keep runtime writes inside those local paths and keep dummy files free of live data. Git shares only the listed dummy files under `workspace/` and `store/`.

### Knowledge routing and project scope

`store/knowledge/routes.md` lists shared topic labels and stable record IDs. Run `waystone route` with request context to include project titles and history links after scope is resolved. Open records through `waystone show` so routed recall uses the same eligibility checks as search and history.

1. Waystone uses a local `workspace/projects.toml` catalog of known project IDs, names, aliases, and dedicated workspace or repository roots. See the [catalog example](reference.md#project-catalog). It looks at the current request or payload entry, its task or story context if available, and canonical workspace or evidence paths. Use the most specific dedicated root. Keep shared workspaces unmapped. A unique project alias or repository reference counts when it identifies the subject of the work. An incidental mention or quoted reference alone supplies insufficient evidence.
2. Infer a single project when the relevant evidence agrees. A mapped workspace can supply the scope for a short follow-up. Clearly general, personal, or shared Development requests use their relevant non-project scope and need no clarification. Resolve each imported entry independently so a mixed payload can contain several projects.
3. When a project matters and the evidence is missing, conflicting, or points to multiple projects, return `needs_clarification` with a short question and any plausible project names. Surface that question to the user. Hold the affected import entry in staging and leave project recall pending until the user answers. Continue unrelated entries. A confirmed answer applies to the request or entry in question.
4. Apply the resolved scope to search, direct record lookup, routed links, history, and Markdown fallback. A record ID alone supplies no scope. Record the evidence used to assign an imported entry’s scope, including a user confirmation when applicable. This policy governs Waystone recall within the user’s local account. OS permissions govern direct file access.

### Compact recall

The retrieval agent calls `recall` with the original scope context and focused keywords. Waystone filters current Markdown through the same eligibility and revocation checks as `show`. It keeps all instruction triggers and preferences separate from the ranked lessons so a user does not have to repeat a preference. A temporary FTS5 table ranks eligible lessons with the Porter tokenizer and gives titles more weight than bodies. Literal search keeps its own index and query contract.

New verified publications retain a digest for each source alongside the combined evidence fingerprint. The CLI snapshots eligible records and receipts under the store lock, then releases it before checking source files. A direct edit breaks the receipt match and requires verification. The writer rechecks primary evidence for new lessons and skips unchanged recall.

When an explicit prompt changes a preference, review binds it to the current preference with the same title and scope. The previous revision stays active until approval. A changed target invalidates the displayed proposal. The single writer saves the old preference in history and replaces the current topic under its stable ID.

### FTS5 search

- Build one SQLite index at `store/state/search.sqlite3`. Project each published Markdown record into a `memory_records` table with a stable record ID, scope, status, history tier, source path, and confirmation date. Use the same SQLite row ID in the `memory_fts` FTS5 table. Index the record title and body with the `unicode61` tokenizer. Keep metadata available for ordinary SQL filters.
- Build a literal, escaped FTS5 expression from words and quoted phrases, then bind it as a `MATCH` parameter. A query such as `"Linux Mint" screenshots` requires the phrase and the word. Filter by allowed scopes and by the requested tier in SQL. Routine search uses current topics. `--history` includes recent records and monthly summaries with dates and status in the result. Codex can try related keywords if an initial search comes back empty.
- Order matches by `bm25(memory_fts)` ascending and use `snippet()` for an excerpt. Check the source revision, record status, scope, and forget markers before returning each result. A stale index row supplies no excerpt. Continue through ranked matches until there are five eligible results or the matches run out. `show` resolves the record ID to its Markdown source.
- Record Markdown starts with a single JSON metadata comment, a level-one title, and a body. Accept valid direct edits to titles and bodies. Detect changed revisions before recall and use the scoped Markdown fallback for affected records while the index catches up. Use Waystone’s commands to change scope or forget a record. The single writer builds replacement metadata and FTS rows together on publication and swaps in the finished index. Recall uses an in-memory FTS index over eligible Markdown when the on-disk index is stale or unavailable. Serialize review decisions, publication, forget, compaction, and rebuild. Record unfinished work durably so a retry can finish an index update after a Markdown write. `rebuild` recreates the index from eligible Markdown, applies current revocations, and replaces the old index after the new one is complete. [SQLite FTS5](https://sqlite.org/fts5.html)

## Retention and forgetting

Current topics remain available until changed, retired or forgotten. Recent history holds after-action reviews and prior versions. After 30 days the history component groups older records by month and scope. Members retain their own IDs, sources and revocation checks.

The forget command saves IDs and content hashes before cleanup. It removes linked topics, queue entries and staged copies, scrubs receipts and rebuilds affected summaries and search. A restored copy stays hidden through revocation checks. A different lesson may cite the same source. Fresh evidence for the same forgotten lesson needs review. The operating guide covers [cleanup and recovery](operations.md).

## Folder-based Kanban

A user story describes a bounded outcome with a clear completion condition. Its tasks are the smaller units of work needed to deliver it. Codex links follow-ups to the same task while the outcome stays the same. A separate bounded request becomes another task in that story if it serves the same outcome, or a new story if it has a completion condition of its own.

```text
workspace/work/<backlog|active|closed>/<story-id>/
├── story.md               # Outcome, scope, and completion condition
├── tasks/<task-id>.md     # Bounded task, checkbox status, and evidence links
└── log.md                 # Short record of meaningful work
```

The parent folder is the story state. A new story is written in a temporary directory and appears in `backlog` once complete. It moves to `active` when picked up, and moves to `closed` as its archive after its completion condition is met. A task stays with its story and is marked complete in its own file. `waystone story move` renames the entire folder in one operation without overwriting an existing story. Reopening moves the same folder back to `active`. Allocate story IDs globally as `u1`, `u2`, and so on. Allocate task IDs within each story as `u1-t1`, `u1-t2`, `u2-t1`, and so on. Persist the next numbers under `store/state/` and allocate them through the single writer. Keep numbers increasing across moves, reopenings, and deletions. Store links by story and task ID so they resolve after moves.
