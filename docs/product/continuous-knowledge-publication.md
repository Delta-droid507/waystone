# Continuous knowledge publication

This specification defines the behavior of the [candidate queue](architecture.md#candidate-queue). The [CLI reference](reference.md) describes the implemented contract. The [rollout checks](verification.md) distinguish worker recovery from host-dependent capture.

## Outcome

During ordinary local Codex work, an agent notices a durable lesson, records its evidence, and continues working. Waystone publishes eligible knowledge locally without waiting for a “remember this” message, an approval click, a story closing, or another chat. The next relevant task can recall it through the ordinary router. Publication means writing to the owner’s local knowledge store. It grants no permissions and sends nothing externally.

**Service target** · Attempt publication immediately after durable capture. While the local worker is healthy and the machine is awake, pick up interrupted captures within 60 seconds. Count latency from durable receipt. Report missed capture opportunities separately from publication failures.

## A practical case

The CLI stopped finding Waystone after the architecture file moved into `docs/`. A failed invocation, the source change, and a successful invocation from another workspace support a reusable Development lesson. Codex submits it as soon as the fix is verified. Waystone publishes a current topic such as “Locating Waystone from an unrelated workspace” and associates it with the task. Later, an agent diagnosing the same symptom can find the lesson by searching for “installation root”. A timeline of the failure belongs in the work log.

## Dedicated agents and source layout

Every normal Codex task starts with direct checked recall. Use `waystone_retrieval` for ambiguous scope, conflicting evidence or reconciliation of several records. The dedicated `waystone_writer` agent evaluates verified work and checks for missed lessons before the parent finishes. Pass the original scope context and primary evidence between these roles. Only the writer submits a given finding. Specialists must complete their own role without spawning another specialist. The background service never launches an agent. See [ADR 0002](../adr/0002-dedicated-agents.md).

Keep Python modules directly in `src/`. Keep the installed package name `waystone` and test the CLI from an unrelated workspace. Keep only directories in `docs/` and only one README at the repository root. Put technical material in [product](../../README.md#product-documentation) and dated decision records in [adr](../../README.md#architecture-decision-records). Provide a tested tutorial, operating instructions, CLI reference and an explanation of the architecture.

## Two independent responsibilities

1. **Codex identifies lessons.** At a verified outcome, a durable user correction, or a change to an established rule, evaluate whether the next agent would act differently. At turn completion, check for any missed lesson. Keep related follow-ups on the same task. Ordinary local chats can contribute knowledge without creating artificial stories. Submit only the reusable conclusion and compact evidence references. Leave transcripts and chat retention to Codex.
2. **Waystone delivers accepted events.** The CLI durably queues each event and immediately runs the decision and publication path for that event. A per-user worker runs the same path on login and at least once per minute, including while Codex is closed. No subsequent chat or user command is needed to drain the queue.

A timer can recover a saved event only. For reliable capture, connect a local Codex integration to supported turn-completion events and verified work checkpoints. Verify actual event availability in each client during implementation. Persist a per-session cursor and an opaque event reference only after a durable disposition (captured, duplicate, skipped with reason, or unresolved). Retry unacknowledged references where the host permits replay. Never infer a lesson from a missing event. Where only agent instructions are available, report capture as **best effort**. Expose the last observed checkpoint and any gaps separately from worker health.

## Capture contract

Extend `waystone capture` JSON on stdin. The adapter supplies a stable source event ID per distinct lesson in a turn, event time, evidence class and references. Derive the origin from the ingestion path. A caller-supplied label alone cannot authorize a policy decision.

```json
{
  "title": "Locating Waystone from an unrelated workspace",
  "lesson": "Resolve the editable installation from the package layout and pyproject.toml. Moving documentation must not change the selected store.",
  "kind": "lesson",
  "scope": "development",
  "sources": ["src/cli.py#default_root", "tests/test_cli.py#test_default_root_from_an_unrelated_workspace"],
  "source_event_id": "example-session/turn-12/finding-1",
  "observed_at": "2026-12-14T09:30:00+01:00",
  "evidence_type": "verified_outcome",
  "story_id": "u3",
  "task_id": "u3-t2"
}
```

The example illustrates the live contract. Replace the illustrative work IDs and timestamp with the actual checkpoint. Require a traceable result or attributable user statement. Resolve context using the existing project catalog, workspace and task. Validate supplied IDs against the same story and scope. Store minimal references, never raw command output or chat bodies. If scope is ambiguous, persist a restricted unresolved item before acknowledging it. Retry resolution with new context. Never silently broaden project knowledge to general scope.

## Automatic decisions

Apply the following rules in order under the existing store lock. Record a stable reason code for each decision.

| Condition | Disposition |
| --- | --- |
| Previously completed event, repeated delivery or identical current lesson | Return its receipt or link existing evidence. Avoid a second topic or history entry. |
| Revoked material, rejected replay, invalid owner or invalid evidence | Block publication. Revocation overrides any earlier success receipt. Fresh evidence for a forgotten lesson follows the existing explicit relearning rule. |
| Unresolved scope, conflicting evidence, stale target, uncertain provenance or imported material | Isolate the item for clarification or review. Continue processing independent events. |
| Trusted instruction, tool permission or automatic workflow change | Keep as a review exception. A learned procedure can be stored as advisory knowledge without becoming an instruction. |
| Durable response preference inferred by the writer from an attributable user statement | Publish within its evidenced scope. A one-off request stays local to the task. |
| A reusable fact or technical lesson the user reported directly | Publish with user attribution and flag it for independent verification. |
| Verified reusable fact, technique, correction or decision supported by an owning source | Publish as a current topic. Mark volatile facts `time_sensitive` for later verification. |
| After-action account of a particular event | Publish to recent history. Extract a separate current lesson only when it has independent practical value. |
| Speculation, routine activity or no reusable conclusion | Skip. Retain a reason count only. |

One well-supported interaction in the same scope can establish a change. For updates require the target ID and expected revision. Re-read both immediately before writing. Retain the prior revision in history. If the underlying subject is the same, update its stable record and leave the replacement current. A genuine retirement or supersession records the old and new states and evidence. Nominate at most one follow-up per transition keyed by record and revision pair. A follow-up must add a distinct future action. Repetition, generated summaries, prior recall, and the worker’s own output cannot serve as new evidence.

## Writer and recovery

- In `learning.py`, separate deciding from committing. Use `queued` for newly captured live events and `auto_pending_publication` for a durable automatic decision. Keep `pending` for manual exceptions and `approved_pending_publication` for existing human decisions. Extend queue validation, revision hashing, expiry, retry, review and status together.
- Bind the automatic decision to candidate revision, target revision, scope, evidence fingerprint and policy version. Store `decision_source` as `automatic` or `user`, the reason, and decision time. Never manufacture a user approval. Validate the decision again before writing. Invalidate outdated decisions and reassess from fresh evidence.
- Reuse the single writer in `Learning._publish`. Recheck revocations and terminal receipts, snapshot once, write canonical Markdown atomically, regenerate affected routes and history groups, refresh SQLite FTS5, persist the outcome, then remove the queue file. Preserve the existing event ID through retries. If Markdown already contains the event, finish any missing downstream work exactly once. Acknowledge `published` only after recovery completes.
- In `cli.py`, keep the explicit `--root` override and existing JSON interfaces. Return the event ID, disposition, scope, reason and published record ID when available. Run bounded batches through `process-queue`, oldest due first. Separate frequent queue draining from expensive history maintenance. Release the lock between batches. Keep model calls and evidence gathering outside the lock.
- Use one user-level timer and a short-lived service invoking the installed virtualenv executable with an absolute store root. Skip overlapping runs. On login or resume drain overdue work. Retry transient errors after 1, 5 and 15 minutes, then isolate the failing event. After three consecutive store-wide failures pause promotion, continue durable capture where possible and issue one notice. Use periodic health checks to resume automatically when the store is consistent. Surface recovery once.
- Preserve the 30-day expiry for undecided exceptions and the existing 30-day recent history and monthly summaries. An interrupted write remains recoverable. Apply forgetting to new staging, evidence references, receipts and summaries, retaining only minimal revocation markers. Do not retain candidate text in service logs.
