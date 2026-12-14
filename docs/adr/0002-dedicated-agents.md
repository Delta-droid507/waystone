# 0002 · Separate knowledge retrieval from writing

Accepted on 2026-12-14.

## Context

A delegated lookup can lose project context if it starts in a different workspace. Several agents submitting the same finding also make the source of a correction harder to establish.

## Decision

Use two dedicated Codex agents for normal Waystone work. The parent assigns every lookup to `waystone_retrieval`. It returns scoped references and applicable guidance. The parent passes that handoff, the verified outcome and a stable event identifier to `waystone_writer`. This agent checks original evidence and submits the lesson once or returns a reason to skip. The parent retains responsibility for work logs and user decisions.

## Consequences

Even a simple lookup incurs delegation overhead. Both agents inherit the host’s permissions. Their separation is an operating rule. The store independently checks eligibility, revocations and publication decisions. A host without agent support must surface that limitation.
