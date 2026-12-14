import json
import sqlite3
import unittest

import measure_wseb

import test_cli


class WSEB(unittest.TestCase):
    setUp = test_cli.WaystoneCLI.setUp
    cli = test_cli.WaystoneCLI.cli
    approve = test_cli.WaystoneCLI.approve
    capture = test_cli.WaystoneCLI.capture
    catalog = test_cli.WaystoneCLI.catalog

    def prefer(self, turn, choice, cwd=None):
        from test_signals import learn, prompt_event

        event = prompt_event(self.root, "Always reply in " + choice + ".", turn, cwd)
        learn(self.cli, event, "Preferred language", f"Reply in {choice}.")

    def test_change_needs_review_and_replaces_the_old_preference(self):
        self.cli("mode", "automatic")
        self.prefer("a", "Dutch")
        old = self.cli("search", "Dutch")[0]["id"]
        self.prefer("b", "English")
        self.assertEqual(self.cli("search", "English"), [])
        event = self.cli("review", "list")[0]["event_id"]
        change = self.cli("review", "show", event)
        self.assertEqual(change["would_change"]["id"], old)
        self.assertEqual(self.approve(event)["record_id"], old)
        self.assertFalse(self.cli("search", "Dutch"))
        self.assertTrue(self.cli("search", "Dutch", "--history"))
        choices = self.cli("recall", "Prepare a budget", "--check-sources")["preferences"]
        self.assertEqual([item["finding"] for item in choices], ["Reply in English."])
        self.assertNotIn("verification_required", choices[0])
        self.assertIn("approved", choices[0]["evidence"])

    def test_pending_preferences_rebind_on_review_if_another_was_approved(self):
        self.prefer("a", "Dutch")
        self.prefer("b", "English")
        first, second = self.cli("review", "list")
        proposal = self.cli("review", "show", second["event_id"])
        self.assertIsNone(proposal["would_change"])
        current = self.approve(first["event_id"])["record_id"]
        self.cli("review", "approve", second["event_id"], "--revision", proposal["revision"], success=False)
        self.assertEqual(self.approve(second["event_id"])["record_id"], current)
        self.assertEqual(len(self.cli("search", "Preferred")), 1)

    def test_recall_includes_scoped_preferences_and_keeps_all_instruction_routes(self):
        self.catalog()
        self.cli("mode", "automatic")
        self.prefer("a", "Dutch", "/example/orchid")
        rule = self.approve(self.capture("Printing", "Use A4.", kind="instruction"))["record_id"]
        result = self.cli("recall", "Meeting notes")
        self.assertEqual(result["read_when"], {rule: "Printing"})
        self.assertEqual(result["preferences"], [])
        self.assertEqual(self.cli("recall", "Meeting notes", "--context-json",
                                  '{"workspace":"/example/orchid"}')["preferences"][0]["finding"],
                         "Reply in Dutch.")
        result = self.cli("recall", "Compare Orchid and Cedar")
        self.assertEqual(result["status"], "needs_clarification")
        self.assertNotIn("Dutch", json.dumps(result))

    def test_recall_finds_inflections_and_uses_current_markdown_only(self):
        topic = self.approve(self.capture("Efficiency benchmarks", "Measure tokens across agents.",
                                          time_sensitive=True))["record_id"]
        self.assertFalse(self.cli("search", "token efficiency"))
        for query in ("token efficiency", "How do I measure effectiveness benchmarks?", "tokens"):
            hit = self.cli("recall", query)["lessons"][0]
            self.assertEqual(hit["id"], topic)
            self.assertEqual(hit["finding"], "Measure tokens across agents.")
            self.assertTrue(hit["verification_required"])
            self.assertNotIn("event_id", hit)
        self.assertFalse(self.cli("recall", "unrelated query")["lessons"])
        path = self.root / self.cli("show", topic)["path"]
        path.write_text(path.read_text().replace("Measure tokens", "Check latency"))
        self.assertFalse(self.cli("recall", "token")["lessons"])
        self.assertEqual(self.cli("recall", "latency")["lessons"][0]["id"], topic)
        self.cli("forget", topic)
        self.assertFalse(self.cli("recall", "latency")["lessons"])
        self.cli("explain", topic, success=False)

    def test_explanation_distinguishes_changed_missing_and_matching_evidence(self):
        self.cli("mode", "automatic")
        source = self.root / "result.md"
        source.write_text("Test passed in staging. Production untested.")
        event = dict(source_event_id="test", observed_at="2026-03-01T10:00:00+00:00",
                     evidence_type="verified_outcome", title="Deployment",
                     lesson="The test passed in staging. Production remains untested.",
                     sources=["result.md#Test passed"], time_sensitive=True)
        record = self.cli("capture", data=event)["record_id"]
        explanation = self.cli("explain", record, "--no-check-sources")
        self.assertEqual(explanation["finding"], event["lesson"])
        self.assertEqual(explanation["sources"], event["sources"])
        self.assertIn("time-sensitive", explanation["limits"])
        self.assertIn("unchecked", explanation["evidence"])
        self.assertIn("match", self.cli("explain", record, "--check-sources")["evidence"])
        source.write_text("Test passed only once.")
        self.assertIn("changed", self.cli("explain", record, "--check-sources")["evidence"])
        source.unlink()
        self.assertIn("unverified", self.cli("explain", record, "--check-sources")["evidence"])

    def test_automatic_checks_identify_one_changed_source_and_missing_anchor(self):
        self.cli("mode", "automatic")
        (self.root / "plan").write_text("staging")
        (self.root / "result").write_text("passed")
        event = dict(source_event_id="checks", observed_at="2026-03-01T10:00:00+00:00",
                     evidence_type="verified_outcome", title="Release tests", lesson="Staging passed.",
                     sources=["plan#staging", "result#passed"])
        topic = self.cli("capture", data=event)["record_id"]
        (self.root / "result").write_text("passed twice")
        result = self.cli("explain", topic)
        self.assertEqual(result["checks"], {"plan#staging": "match", "result#passed": "changed"})
        self.assertIn("result#passed", result["next_check"])
        (self.root / "result").write_text("failed")
        self.assertEqual(self.cli("explain", topic)["checks"]["result#passed"], "anchor missing")
        self.assertEqual(self.cli("recall", "staging", "--check-sources")["lessons"][0]["checks"],
                         {"plan#staging": "match", "result#passed": "anchor missing"})
        path = self.root / self.cli("show", topic)["path"]
        path.write_text(path.read_text().replace("Staging passed.", "Edited claim."))
        self.assertIn("edited", self.cli("explain", topic)["evidence"])

    def test_missing_anchor_goes_to_review_and_derived_routes_are_blocked(self):
        self.cli("mode", "automatic")
        (self.root / "policy.py").write_text("def inspect_source(): pass")

        def capture(source, event):
            return self.cli("capture", data=dict(source_event_id=event,
                            observed_at="2026-03-01T10:00:00+00:00", evidence_type="verified_outcome",
                            title=event, lesson="Check the file for a matching anchor.", sources=[source]))
        self.assertEqual(capture("policy.py#missing", "missing")["reason"], "uncertain_provenance")
        self.assertEqual(capture("store/knowledge/routes.md", "derived")["reason"], "invalid_evidence")
        self.assertEqual(capture("policy.py#inspect_source", "verified")["status"], "published")

    def test_exact_terms_take_priority_and_long_lessons_require_show(self):
        target = self.approve(self.capture("Archive retention", "Keep two copies."))["record_id"]
        other = self.approve(self.capture("Archive review", "File list. " * 90))["record_id"]
        hits = self.cli("recall", "Archive retention")["lessons"]
        self.assertEqual([hit["id"] for hit in hits], [target])
        long = self.cli("recall", "review")["lessons"][0]
        self.assertTrue(long["needs_show"])
        self.assertNotIn("finding", long)
        self.assertEqual(long["id"], other)
        self.assertEqual(self.cli("explain", other)["finding"], ("File list. " * 90).strip())

    def test_known_task_recovers_a_lesson_without_repeating_keywords(self):
        story = self.cli("story", "add", "Ship", "--done-when", "Delivered",
                         "--context-json", '{"scope":"development"}')
        task = self.cli("task", "add", story["id"], "Export")
        topic = self.approve(self.capture(task_id=task["id"]))["record_id"]
        self.assertEqual(self.cli("recall", "resume")["lessons"], [])
        context = json.dumps({"task_id": task["id"]})
        self.assertEqual(self.cli("recall", "resume", "--context-json", context)["lessons"][0]["id"], topic)

    def test_scoped_explain_cannot_bypass_project_or_history(self):
        self.catalog()
        context = {"workspace": "/example/orchid"}
        topic = self.approve(self.capture(scope="projects/orchid", context=context))["record_id"]
        self.cli("explain", topic, success=False)
        self.assertEqual(self.cli("recall", "exports", "--check-sources")["lessons"], [])
        self.assertEqual(self.cli("explain", topic, "--context-json", json.dumps(context))["id"], topic)
        past = self.approve(self.capture("Release", "A historical release.", kind="after_action"))["record_id"]
        self.cli("explain", past, success=False)
        self.assertFalse(self.cli("recall", "historical")["lessons"])

    def test_generated_roles_use_checked_recall_and_avoid_duplicate_lookups(self):
        roles = self.cli("integration")
        self.assertIn("recall QUERY --check-sources", roles["waystone_retrieval.toml"])
        self.assertIn("needs_show", roles["waystone_retrieval.toml"])
        self.assertIn("Independently assess the turn", roles["waystone_writer.toml"])


class UsageComparison(unittest.TestCase):
    def test_counts_all_participants_once_and_refuses_incomplete_or_unmatched_runs(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE threads(id, agent_role, model, tokens_used, first_user_message);
            CREATE TABLE thread_spawn_edges(parent_thread_id, child_thread_id);
        """)
        for run in ("before", "after"):
            db.execute("INSERT INTO threads VALUES (?, NULL, 'model', 100, 'request')", (run,))
            for role in ("waystone_retrieval", "waystone_writer"):
                db.execute("INSERT INTO threads VALUES (?, ?, 'model', 50, '')", (run + role, role))
                db.execute("INSERT INTO thread_spawn_edges VALUES (?, ?)", (run, run + role))
        db.execute("UPDATE threads SET tokens_used = 80 WHERE id = 'after'")
        self.assertEqual(measure_wseb.compare(db, "before", "after")["token_change_percent"], -10)
        db.execute("UPDATE threads SET first_user_message = 'unrelated' WHERE id = 'after'")
        with self.assertRaisesRegex(ValueError, "prompt"):
            measure_wseb.compare(db, "before", "after")
        db.execute("DELETE FROM threads WHERE id = 'afterwaystone_writer'")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            measure_wseb.usage(db, "after")

    def test_direct_recall_is_part_of_parent_usage(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE threads(id, agent_role, model, tokens_used, first_user_message);
            CREATE TABLE thread_spawn_edges(parent_thread_id, child_thread_id);
            INSERT INTO threads VALUES ('before', NULL, 'model', 100, 'request'),
                ('recall', 'waystone_retrieval', 'model', 40, ''),
                ('before-writer', 'waystone_writer', 'model', 50, ''),
                ('after', NULL, 'model', 120, 'request'),
                ('after-writer', 'waystone_writer', 'model', 50, ''),
                ('retry', 'waystone_writer', 'model', 5, '');
            INSERT INTO thread_spawn_edges VALUES ('before', 'recall'), ('before', 'before-writer'),
                ('after', 'after-writer'), ('after', 'retry');
        """)
        result = measure_wseb.compare(db, "before", "after")
        self.assertEqual(result["after"]["tokens"], {"parent": 120, "waystone_writer": 55})
        self.assertEqual(result["after"]["retrieval"], "parent_only")
        self.assertEqual(result["after"]["total"], 175)
