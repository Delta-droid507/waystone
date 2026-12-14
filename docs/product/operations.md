# Operate continuous publication

Use the installed executable from the intended workspace. The examples below assume Bash and start at the repository root. Only configure a store and Codex home that you own. New automatic events can immediately change what future sessions recall.

## Connect Codex and the user timer

1. Confirm the active Codex home. Run `printf '%s\n' "$CODEX_HOME"` and check the client uses that directory. Configure any dedicated workspace roots in `workspace/projects.toml` using [the example catalog](reference.md#project-catalog).
2. Generate the runtime files into an empty staging directory. Review their absolute paths before installing them.

   ```sh
   waystone="$PWD/.venv/bin/waystone"
   staging=$(mktemp -d)
   "$waystone" integration | .venv/bin/python -c 'import json,sys,pathlib; out=pathlib.Path(sys.argv[1]); [(out/name).write_text(body) for name,body in json.load(sys.stdin).items()]' "$staging"
   ```

3. Install `waystone_retrieval.toml` and `waystone_writer.toml` in `$CODEX_HOME/agents/`. Install `hooks.json` in `$CODEX_HOME/`. Preserve existing hooks by merging event arrays if the file already exists. Open `/hooks` in Codex and review the command for each event before trusting it. Until trusted, the configured prompt, stop and interruption hooks can remain inactive. See [custom agents](https://learn.chatgpt.com/docs/agent-configuration/subagents) and [hook configuration](https://learn.chatgpt.com/docs/hooks).
4. Have the parent read the local routing instructions on each task. Assign every lookup to `waystone_retrieval` and every learning checkpoint to `waystone_writer`, passing the original workspace and work IDs. Use one stable source event ID per finding. A specialist completes its own role without spawning more agents.
5. Install the two unit files in `~/.config/systemd/user/`. Check for existing definitions before replacing files. Then start the timer.

   ```sh
   systemctl --user daemon-reload
   systemctl --user enable --now waystone.timer
   systemctl --user list-timers waystone.timer
   "$waystone" status
   ```

6. Confirm that `last_successful_drain` advances. In a fresh local Codex session, check that the named agents run and that completion updates `last_checkpoint`. A missing event leaves capture best effort. An outstanding prompt or interruption can indicate a gap.
7. Run `"$waystone" mode automatic` to enable qualifying new events. Use `"$waystone" mode review-only` to stop further automatic commits. To stop background recovery as well, run `systemctl --user disable --now waystone.timer`. These actions preserve the knowledge and queue. Re-enable the timer to resume recovery.

## Resolve exceptions and correct knowledge

- Check `review list` and inspect the exact text with `review show EVENT`. For an unresolved scope, confirm the project with the owner and run `resolve EVENT PROJECT`. Use the catalog ID.
- For human decisions, use `review approve EVENT --revision REVISION` only with the owner’s approval of that exact candidate. Use `review reject EVENT` to discard it or `review renew EVENT` to extend its window.
- To correct a lesson, get its current `revision` with `show RECORD --context-json JSON`. Provide that value as `expected_revision` together with `record_id`, a new event ID and fresh evidence in [live capture](reference.md#live-capture). Check `show` again and use `search QUERY --history` for the previous version.
- Forgetting removes linked material and leaves revocation markers. Verify the record and intent before running `forget RECORD`. If cleanup is incomplete, fix the reported paths and repeat the command. Verify scoped search and history. Record missed lessons with `report missed` and wrong publications with `report wrong`.

## Recover delayed work

Check `status` for the oldest event, retry times, failure codes and pause state. Retries wait 1, 5 and 15 minutes. A fourth failure isolates that event. Fix the cause and run `process-queue` manually to retry isolated work. Repeat for further batches. A published receipt and a current index confirm completion. Search can already find Markdown while an index update is incomplete. If a correction returns `earlier_publication`, let the earlier event finish first. The correction stays queued.

After three consecutive store-wide failures, check local access, disk space and revocation state. Preserve revocation markers. The worker probes the store and resumes after a successful check. Look for the recovery notice and a newer successful drain. If the timer is inactive, check `systemctl --user status waystone.timer waystone.service`. A oneshot service normally exits between runs.
