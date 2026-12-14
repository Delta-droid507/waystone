# Verify a Waystone rollout

Use these acceptance checks after changing [continuous publication](continuous-knowledge-publication.md). Work in a disposable store for failure injection. Only use real, verified lessons in the owner’s store.

## Cutover and recovery

1. Check the decision path and shared writer first. Preserve existing pending items for human review and retry prior approvals. Keep the one-time import flow separate. Introduce an explicit cutover boundary so previously queued proposals cannot silently become automatic.
2. Verify the [installed integration](operations.md). At cutover update `store/CODEX.md`, the README and the architecture’s queue description together. Keep the global router short. Skip routine success notices. Notify once when an exception requires attention.
3. Check `waystone status` for capture mode, last checkpoint, last successful drain, oldest outstanding event, counts by decision and failure reason, and paused state. Provide a recent publication list with record IDs, evidence and revision. Allow corrections by ID and removal with `forget`. Provide a reversible switch to review-only mode that also stops queued automatic decisions before commit.
4. Follow a real change through ordinary work, capture, automatic publication and recall from another session. Record the event ID, decision reason, record ID and timing in the story log. Observe recovery across a real interruption and check that retries produce one searchable record. Track missed lessons and wrong publications as they occur. Keep capture reliability and successful publication visible as separate outcomes.

**Completion condition** · A normal local session produces a useful, sourced lesson without an explicit memory request. Waystone publishes it without manual approval, another session retrieves it in scope, and the user can inspect, correct or forget it. A queued lesson left by an interrupted session can reach the same result without reopening Codex.

## Dedicated agents and documentation

1. Start a fresh read-only session outside the project. Ask for the evidence behind the new topic. Verify that `waystone_retrieval` returns the right ID and scope and that the writer skips new capture based on recall alone.
2. On a verified change, check that `waystone_writer` submits one stable event. Replaying it must return the receipt without adding another topic. Confirm that the original task and sources survive in `show`.
3. Check `systemctl --user list-timers waystone.timer` and compare two observations of `last_successful_drain`. A timer cannot establish whether a client emitted a checkpoint. Look for actual prompt and stop observations before crediting a client with delivery.
4. Run `python3 -B -m unittest discover -s tests` from the repository root. Follow the [tutorial](tutorial.md) in a new temporary directory and check the links from the [product index](../../README.md#product-documentation).
