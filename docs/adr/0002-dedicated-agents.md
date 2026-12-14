# 0002 · Separate knowledge retrieval from writing

Accepted on 2026-12-14.

## Context

A delegated lookup can lose project context if it starts in a different workspace. Several agents submitting the same finding also make the source of a correction harder to establish.

## Decision

The parent starts with direct checked recall using the original request and workspace. Delegate ambiguous scope, conflicting evidence, and reconciliation of several records to `waystone_retrieval`. Pass the checked result so the specialist can continue from it.

Keep an independent `waystone_writer` assessment of every turn. Only the writer submits a given finding. Use the persistent display names **waystone recall** and **waystone writer**. The parent owns any work logs the user chooses to keep.

## Consequences

Routine lookup needs one CLI invocation and can use scoped results without a retrieval-agent round trip. The writer still assesses ordinary feedback independently. The store continues to enforce eligibility, revocations and publication decisions. See [the Codex workflow](../product/session-workflow.md).
