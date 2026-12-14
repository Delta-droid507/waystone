# Waystone

Waystone gives local Codex sessions a shared, searchable record of verified lessons. Two dedicated agents handle scoped retrieval and writing. Markdown holds the knowledge, SQLite FTS5 ranks results and a user timer recovers interrupted publications.

## Waystone Efficiency Benchmarks (WSEB)

WSEB has four pillars. Compare versions on the same sequence of tasks with the same model and starting knowledge. Report each pillar separately so trade-offs stay visible.

1. **Retrieval efficiency.** How many tokens does `waystone_retrieval` use to find the relevant instructions, preferences and lessons and return the evidence the task needs?
2. **Writing efficiency.** How many tokens does `waystone_writer` use to verify a finding and correctly decide whether to save a new lesson, update an existing one, request review or skip it?
3. **How well the agent learns to help the user.** After the user explains a goal or corrects a misunderstanding, how often does the agent apply that lesson correctly in a later session without a reminder?
4. **How well the agent helps the user understand gathered knowledge.** After the agent explains a finding, can the user describe it in their own words, identify the supporting evidence and explain what remains uncertain?

Also compare total input and output tokens across all agents, including retries, at the same task quality. This catches work that shifts from one agent to another.

See [how to run the benchmarks](docs/product/wseb.md) and compare the results.

## Install

Use Linux with Python 3.11 or later and SQLite FTS5. Run these commands from the repository root.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir -e .
.venv/bin/waystone --help
```

The first invocation against a store makes that directory owner-only. Use a dedicated directory. New stores start in review-only mode. Automatic publication applies to eligible new live events after cutover. Imports, permissions, trusted instructions and unresolved exceptions still require attention.

## Product documentation

| What you need | Start here |
| --- | --- |
| Publish and find a first lesson safely | [Try automatic publication](docs/product/tutorial.md) |
| Connect Codex, recover a queue, correct or forget a lesson | [Operate Waystone](docs/product/operations.md) |
| Check a command, field or response | [CLI and capture reference](docs/product/reference.md) |
| Understand what survives a crash or a correction | [How Waystone remembers a lesson](docs/product/architecture.md) |
| Check requirements and acceptance criteria | [Continuous publication specification](docs/product/continuous-knowledge-publication.md) and [rollout checks](docs/product/verification.md) |

## Architecture decision records

These records preserve the reasoning at the time of each decision. Supersede a decision with a new record when it changes.

- [0001 · Publish locally through one recoverable writer](docs/adr/0001-local-publication.md) covers the commit boundary and review exceptions.
- [0002 · Separate knowledge retrieval from writing](docs/adr/0002-dedicated-agents.md) defines the dedicated Codex roles.
- [0003 · Map the Python package directly to src](docs/adr/0003-flat-source.md) explains how installation stays independent of documentation.

## Development

The Python modules live directly under [src/](src/). Local project mappings, stories and imports live in `workspace/`. Knowledge, queue files and state live in `store/`. Git ignores live data in both directories. Run `python3 -B -m unittest discover -s tests` to exercise the CLI with synthetic stores.
