import re
import unittest

import test_cli


def prompt_event(root, prompt, turn="a", cwd=None):
    return {"hook_event_name": "UserPromptSubmit", "session_id": "sample", "turn_id": turn,
            "prompt": prompt, "cwd": cwd or str(root)}


def observe(cli, event):
    output = cli("checkpoint", data=event)["hookSpecificOutput"]
    assert output["hookEventName"] == "UserPromptSubmit"
    assert event["prompt"] not in output["additionalContext"] or not event["prompt"]
    return re.search(r"observed turn ([a-f0-9]{64})", output["additionalContext"])[1]


def learn(cli, event, title, lesson, kind="preference", **fields):
    signal = observe(cli, event)
    return cli("capture", data={"signal_id": signal, "user_prompt": event["prompt"],
               "source_event_id": signal + "/assessment", "observed_at": "2026-01-01T10:00:00+00:00",
               "evidence_type": "user_statement", "kind": kind, "title": title, "lesson": lesson,
               "context": {"workspace": event["cwd"]}, **fields})


class LearningSignals(unittest.TestCase):
    setUp = test_cli.WaystoneCLI.setUp
    cli = test_cli.WaystoneCLI.cli
    catalog = test_cli.WaystoneCLI.catalog

    def test_writer_can_learn_implicit_preferences_facts_and_techniques(self):
        self.cli("mode", "automatic")
        cases = [
            ("The release ID belongs at the top. I hunted for it twice.", "Release note layout",
             "Show the release ID at the top of release notes.", "preference", "persistent_preference"),
            ("For context, our fiscal year starts in July.", "Fiscal year",
             "The user reports July starts the fiscal year.", "fact", "user_reported"),
            ("Sorting keys first gave me reproducible checksums.", "Checksums",
             "The user reports that sorting keys stabilizes checksums.", "technique", "user_reported"),
        ]
        for number, (message, title, lesson, kind, reason) in enumerate(cases):
            event = prompt_event(self.root, message, str(number))
            receipt = learn(self.cli, event, title, lesson, kind)
            self.assertEqual(receipt["status"], "published")
            self.assertEqual(receipt["reason"], reason)
            explanation = self.cli("explain", receipt["record_id"])
            self.assertEqual(explanation["finding"], lesson)
            if reason == "user_reported":
                self.assertTrue(explanation["verification_required"])
        self.assertEqual(self.cli("status")["learning_signals"]["pending"], 0)

    def test_original_missed_commit_suggestion_uses_generic_writer_path(self):
        self.cli("mode", "automatic")
        event = prompt_event(self.root, "you made a change but didnt give me a git commit name. this was a mistake.")
        title, lesson = "Commit suggestions", "Include an appropriate commit suggestion after repository changes."
        receipt = learn(self.cli, event, title, lesson)
        self.assertEqual(receipt["status"], "published")
        ref = self.cli("recall", "Edit docs")["preferences"][0]["sources"][0].split("#")[1]
        self.assertEqual(self.cli("checkpoint", data=event), {})
        self.cli("forget", receipt["record_id"])
        replay = self.cli("capture", data=dict(signal_id=ref, user_prompt=event["prompt"],
                          source_event_id=ref + "/assessment", observed_at="2026-01-01T10:00:00+00:00",
                          evidence_type="user_statement", title=title, lesson=lesson, kind="preference"))
        self.assertEqual(replay["status"], "revoked")

    def test_observed_prompt_attribution_does_not_authorize_actions(self):
        self.cli("mode", "automatic")
        event = prompt_event(self.root, "Please deploy from now on.")
        ref = observe(self.cli, event)
        capture = dict(signal_id=ref, source_event_id="tested/permission", observed_at="2026-01-01T10:00:00+00:00",
                       kind="permission", evidence_type="user_statement", title="Deployments", lesson="Deploy on reply.")
        self.cli("capture", data={**capture, "user_prompt": "Forged user text."}, success=False)
        self.assertEqual(self.cli("status")["learning_signals"]["pending"], 1)
        result = self.cli("capture", data={**capture, "user_prompt": event["prompt"]})
        self.assertEqual(result["reason"], "authority_change")
        self.assertFalse(self.cli("recall", "deploy")["lessons"])

    def test_routine_and_technical_turns_receive_the_same_assessment(self):
        event = prompt_event(self.root, "Thanks for checking the confidential example.")
        ref = observe(self.cli, event)
        self.assertEqual(observe(self.cli, event), ref)
        self.cli("checkpoint", data={**event, "hook_event_name": "Stop"})
        self.assertEqual(self.cli("status")["learning_signals"]["unassessed"], 1)
        self.cli("signal", ref, "--skip", "routine")
        self.assertEqual(self.cli("status")["learning_signals"]["pending"], 0)
        self.assertEqual(self.cli("checkpoint", data=event), {})
        for path in (self.root / "store/state").glob("*.json"):
            self.assertNotIn("confidential example", path.read_text())

    def test_verified_local_evidence_can_close_an_observed_turn(self):
        self.cli("mode", "automatic")
        ref = observe(self.cli, prompt_event(self.root, "What was causing the label drift?"))
        (self.root / "result.md").write_text("The renderer skipped normalization.")
        receipt = self.cli("capture", data=dict(signal_id=ref, source_event_id="tested/renderer",
                           observed_at="2026-01-01T10:00:00+00:00", kind="technique", evidence_type="verified_outcome",
                           title="Normalization", lesson="Normalize label spacing before rendering.",
                           sources=["result.md#skipped normalization"]))
        self.assertEqual(receipt["reason"], "verified_outcome")
        self.assertEqual(self.cli("status")["learning_signals"]["pending"], 0)

    def test_multiple_findings_can_share_a_turn_and_retries_keep_the_same_receipt(self):
        self.cli("mode", "automatic")
        event = prompt_event(self.root, "Put the ID first. July starts our fiscal year.")
        ref = observe(self.cli, event)
        first = dict(signal_id=ref, user_prompt=event["prompt"], source_event_id="findings/layout",
                     observed_at="2026-01-01T10:00:00+00:00", kind="preference", evidence_type="user_statement",
                     title="Report layout", lesson="Put the ID first.")
        second = dict(first, source_event_id="findings/year", kind="fact",
                      title="Fiscal year", lesson="The user reports a July fiscal year start.")
        saved = self.cli("capture", data=first)
        self.assertEqual(self.cli("capture", data=first), saved)
        self.assertEqual(self.cli("capture", data=second)["status"], "published")
        self.assertEqual(self.cli("status")["learning_signals"]["pending"], 0)
        for path in (self.root / "store/knowledge/topics").rglob("*.md"):
            self.assertNotIn(event["prompt"], path.read_text())

    def test_project_signal_cannot_be_promoted_to_shared_scope(self):
        self.cli("mode", "automatic")
        self.catalog()
        event = prompt_event(self.root, "We use an unusual retention period.", cwd="/example/orchid")
        ref = observe(self.cli, event)
        capture = dict(signal_id=ref, user_prompt=event["prompt"], source_event_id="tested/private",
                       observed_at="2026-01-01T10:00:00+00:00", kind="fact", evidence_type="user_statement",
                       title="Retention", lesson="The user reports a seven-month retention period.")
        self.cli("capture", data=capture, success=False)
        receipt = self.cli("capture", data={**capture, "context": {"workspace": event["cwd"]}})
        self.assertEqual(receipt["scope"], "projects/orchid")
        self.assertFalse(self.cli("recall", "retention")["lessons"])

    def test_project_mentions_in_a_user_statement_do_not_assign_scope(self):
        self.cli("mode", "automatic")
        self.catalog()
        event = prompt_event(self.root, "For Orchid, the title was hard to find. Put titles first across my projects.")
        receipt = learn(self.cli, event, "Title position", "Put report titles first.")
        self.assertEqual(receipt["scope"], "general")
