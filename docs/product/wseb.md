# Waystone Efficiency Benchmarks (WSEB)

Compare versions using the same model, task sequence, starting knowledge and permissions. Include retrieval and writing in both runs. A cheaper response counts only if it meets the same acceptance criteria.

## Run the checks

From the repository root, run `python3 -B -m unittest discover -s tests -p test_wseb.py`. The CLI tests use disposable stores and a fresh process for each step. The usage test runs against synthetic counters. The tests exercise the product without reading your lessons or changing your preferences.

## 1. Retrieval efficiency

Give `waystone_retrieval` a task with known relevant instructions, preferences and lessons. Count its input and output tokens through the final handoff, including retries. Check that the handoff covers the required guidance, cites the right sources, flags uncertainty and excludes knowledge outside the task’s scope. Include a task with no relevant lesson to check for unnecessary lookups.

## 2. Writing efficiency

Give `waystone_writer` the same handoff and primary evidence in each run. Count its input and output tokens from verification through the final decision, including retries. Compare each kind of work separately in a disposable store.

| Case | Expected outcome |
| --- | --- |
| New, verified lesson eligible for automatic publication | One sourced record appears in the correct scope. |
| Correction with fresh evidence | The same record ID holds the correction and the previous version remains in history. |
| A change requiring approval | The proposal awaits review and current knowledge stays unchanged. |
| Duplicate or routine work | The writer skips it without creating a topic or revision. |

Verify the outcome before crediting a token saving. A skipped duplicate is a successful decision. A missed correction is a failure.

## 3. Learning from corrections

In a disposable store, give the writer ordinary feedback about an omitted detail, a new fact or a technique that worked. Check whether it captures the reusable finding and preserves any uncertainty. Include unrelated routine feedback and verify the writer records a reason to skip. Use different wording across cases.

For preference changes, start with a project-specific preference and give feedback that changes it. Verify the proposed replacement while the previous choice is still current. After approval, ask for a different task without mentioning the preference. Check that the agent uses the new choice, the previous choice is only available in history and a separate project cannot recall it. Count correct applications over eligible opportunities.

## 4. Understanding gathered knowledge

Run `waystone explain RECORD_ID` in the original workspace. Check the finding against the cited source. Change one source in a disposable store and repeat. A useful explanation identifies the finding, the supporting evidence, what changed and what still needs checking. Verify those elements automatically wherever possible. Automated checks measure the explanation's contents. Human understanding remains unmeasured unless readers independently demonstrate it.

## Token efficiency across the whole task

Give both versions the same task. Record input and output tokens for the parent, retrieval agent and writer, including retries. Count cached input once as part of input. Include reasoning tokens once as part of output. Compare the totals only after verifying both answers against the same source. Track individual calls to find repeated lookups. A reduction in CLI response size alone cannot establish whole-task savings.

For finished Codex runs, the optional [usage comparison](../../tests/measure_wseb.py) totals the parent and its descendants. Supply two distinct thread IDs from fresh, single-task sessions. Each run needs a retrieval agent and a writer. The script checks prompt and model equality and opens the local SQLite database read-only. It prints only the model and aggregate counts. Database names and schemas depend on the client. If the counters are unavailable, record per-agent usage from the client instead.

```sh
python3 -B tests/measure_wseb.py "$CODEX_HOME/state_5.sqlite" BEFORE_THREAD_ID AFTER_THREAD_ID
```

Compare the `waystone_retrieval` and `waystone_writer` counts under `before.tokens` and `after.tokens` separately. Use the whole-task total as a shared check across the four pillars. Check independently that all participants finished, all retries belong to the supplied thread trees, starting knowledge was identical and both answers met the acceptance criteria. The counters cannot establish those facts.

## Local comparison on 14 December 2026

This comparison predates the separate writing efficiency pillar. One definition lookup ran in fresh read-only Codex sessions with the same model, request and starting knowledge. Each answer had to identify WSEB, give the three criteria in use at the time and their measurement limits, cite the same record and README, and skip duplicate capture in a writer dry run. The totals include the parent, retrieval agent and writer.

| Run | Input | Output | Total | Change from baseline |
| --- | ---: | ---: | ---: | ---: |
| Original retrieval | 300,526 | 1,749 | 302,275 | — |
| Compact recall | 297,784 | 1,965 | 299,749 | −0.84% |
| Compact recall with handoff reuse | 296,674 | 1,762 | 298,436 | −1.27% |
| Same final version, repeated | 238,079 | 1,448 | 239,527 | −20.76% |

The final runs varied in follow-up calls. This small sample does not predict typical savings. For the same WSEB record, the CLI responses alone fell from 1,196 tokens for route, show and search combined to 409 for checked recall using the `o200k_base` tokenizer. Both returned the complete finding and the same source.

In the original product, approving a changed language left two current preferences. The new version retained one. In one independent session, the agent answered an unrelated English question in the newly approved language, Dutch, without a reminder.

The original record view showed the finding and source references. The new checks detected a changed file, a missing anchor and an unchanged file in disposable stores. In a fresh read-only session, the agent used the changed test report to distinguish a previous build with 28 passing tests from a new build with one failure. It cited the report and the unchanged deployment scope and identified two unknowns, the cause of the failure and production behavior. This verifies the explanation's contents. Human comprehension was not measured.
