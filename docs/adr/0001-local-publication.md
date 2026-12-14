# 0001 · Publish locally through one recoverable writer

Accepted on 2026-12-14.

## Context

Reviewing every proposal delays recall. A session can also end after a durable capture or after Markdown changes but before search catches up.

## Decision

Use an explicit automatic cutover. Keep imports, earlier undecided proposals and changes to authority on the review path. Give automatic decisions their own revision binding. Serialize both paths through one writer and persist receipts after downstream work. Run the same recovery path from a user timer.

## Consequences

The owner can pause new automatic commits. Unfinished work that already changed Markdown can finish recovery. The worker can recover only events that reached disk. Capture quality and queue health need separate observations.
