import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPOSITORY = Path(__file__).resolve().parents[1]


class WaystoneCLI(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def cli(self, *args, data=None, success=True):
        invocation = ["-m", "src"]
        if getattr(self, "interrupt_publication", False):
            invocation = ["-c", """
from src.cli import main
from src.learning import Learning
from unittest.mock import patch

finish = Learning.finish

def interrupt(self, candidate, status, record_id=None):
    if status == "published":
        raise OSError("test interrupted before the publication receipt")
    return finish(self, candidate, status, record_id)

with patch.object(Learning, "finish", interrupt):
    raise SystemExit(main())
"""]
        result = subprocess.run(
            [sys.executable, "-B", *invocation, "--root", str(self.root), *args],
            cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(REPOSITORY)},
            input=None if data is None else json.dumps(data),
            text=True,
            capture_output=True,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        return result.stderr

    def test_default_root_from_an_unrelated_workspace(self):
        result = subprocess.run(
            [sys.executable, "-B", "-c", "from src.cli import default_root; print(default_root())"],
            cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(REPOSITORY)},
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()), REPOSITORY)

    def stage(self, entries, name="example.json"):
        staging = self.root / "workspace/imports" / "codex"
        staging.mkdir(parents=True, exist_ok=True)
        path = staging / name
        path.write_text(json.dumps({
            "version": 1, "captured_at": "2026-01-01", "entries": entries,
        }))
        return str(path)

    def approve(self, event_id):
        candidate = self.cli("review", "show", event_id)
        return self.cli("review", "approve", event_id, "--revision", candidate["revision"])

    def test_import_approve_and_recall_one_sourced_lesson(self):
        path = self.stage([{
            "id": "sample", "title": "Portable exports", "lesson": "Verify exported filenames.",
            "scope": "development", "sources": ["codex:example#message-1"],
        }])
        imported = self.cli("import-payload", path)
        event_id = imported["entries"][0]["event_id"]
        self.assertEqual(self.cli("search", "exports"), [])

        publication = self.approve(event_id)

        matches = self.cli("search", '"portable exports" filenames')
        self.assertEqual([match["id"] for match in matches], [publication["record_id"]])
        self.assertEqual(matches[0]["sources"], ["codex:example#message-1"])
        self.assertEqual(self.cli("show", publication["record_id"])["body"], "Verify exported filenames.")
        self.assertEqual(self.cli("import-payload", path)["entries"][0]["status"], "duplicate")

    def catalog(self):
        (self.root / "workspace").mkdir(exist_ok=True)
        (self.root / "workspace/projects.toml").write_text("""
[[projects]]
id = "orchid"
name = "Orchid"
aliases = ["orchid-app"]
roots = ["/example/orchid"]

[[projects]]
id = "cedar"
name = "Cedar"
roots = ["/example/cedar"]
""")

    def capture(self, title="Portable exports", lesson="Verify exported filenames.", **extra):
        return self.cli("capture", data={
            "title": title, "lesson": lesson, "scope": "development",
            "sources": ["codex:example#message-1"], **extra,
        })["event_id"]

    def test_project_evidence_is_inferred_and_conflicts_ask_the_user(self):
        self.catalog()
        path = self.stage([
            {"id": "orchid", "title": "Release checklist", "lesson": "Confirm the release tag.",
             "context": {"workspace": "/example/orchid/release"}, "sources": ["example:1"]},
            {"id": "ambiguous", "title": "Export report", "lesson": "Use a ZIP file.",
             "context": {"workspace": "/example/orchid", "repository": "cedar"}, "sources": ["example:2"]},
            {"id": "general", "title": "Use headings", "lesson": "Use general headings.",
             "scope": "general", "context": {"request": 'Orchid was mentioned as "project Cedar".'},
             "sources": ["example:3"]},
        ])
        entries = self.cli("import-payload", path)["entries"]
        self.assertEqual([entry["status"] for entry in entries], ["pending", "needs_clarification", "pending"])
        self.assertEqual(entries[1]["candidate_project_ids"], ["cedar", "orchid"])
        record_id = self.approve(entries[0]["event_id"])["record_id"]
        self.assertEqual(self.cli("search", "release"), [])
        self.cli("show", record_id, success=False)
        matching = self.cli("search", "release", "--context-json", '{"workspace":"/example/orchid"}')
        self.assertEqual(matching[0]["scope"], "projects/orchid")
        self.assertEqual(self.cli("import-payload", path, "--confirm", "ambiguous=cedar")["entries"][1]["status"], "pending")
        self.assertEqual(self.cli("import-payload", path)["entries"][1]["status"], "duplicate")

    def test_direct_markdown_edit_is_recalled_without_using_a_stale_excerpt(self):
        record_id = self.approve(self.capture())["record_id"]
        self.cli("rebuild")
        record_path = self.root / self.cli("show", record_id)["path"]
        record_path.write_text(record_path.read_text().replace("Verify exported filenames.", "Recheck Unicode names."))
        self.assertEqual(self.cli("search", "filenames"), [])
        self.assertEqual(self.cli("search", "unicode")[0]["id"], record_id)
        self.assertEqual(self.cli("status")["index"], "stale")
        self.cli("rebuild")
        self.assertEqual(self.cli("status")["index"], "current")

    def test_forget_removes_staging_queue_and_backed_up_markdown_from_recall(self):
        path = self.stage([{
            "id": "sample", "title": "Portable exports", "lesson": "Verify exported filenames.",
            "scope": "development", "sources": ["codex:example#message-1"],
        }])
        event_id = self.cli("import-payload", path)["entries"][0]["event_id"]
        record_id = self.approve(event_id)["record_id"]
        record_path = self.root / self.cli("show", record_id)["path"]
        old_contents = record_path.read_text()
        self.capture("More exports", "Check the same export.", record_id=record_id)
        forgotten = self.cli("forget", record_id)
        self.assertEqual(forgotten["status"], "forgotten")
        self.assertNotIn("Verify", Path(path).read_text())
        self.assertEqual(self.cli("review", "list"), [])
        record_path.write_text(old_contents)
        self.cli("rebuild")
        self.assertEqual(self.cli("search", "exports", "--history"), [])
        self.assertEqual(self.cli("capture", data={
            "title": "Portable exports", "lesson": "Verify exported filenames.",
            "scope": "development", "sources": ["codex:example#message-1"],
        })["status"], "revoked")
        new_event = self.capture(sources=["codex:example#new-evidence"])
        self.assertEqual(self.cli("review", "show", new_event)["status"], "pending")

    def test_correction_preserves_history_and_forget_withholds_a_monthly_summary(self):
        record_id = self.approve(self.capture())["record_id"]
        corrected = self.capture("Portable exports", "Verify signed archive names.",
                                 record_id=record_id, sources=["codex:example#correction"])
        self.approve(corrected)
        self.assertEqual(self.cli("search", "filenames"), [])
        old = self.cli("search", "filenames", "--history")[0]
        self.assertEqual(old["status"], "superseded")
        event_path = self.root / old["path"]
        raw = event_path.read_text()
        raw = raw.replace(old["confirmed_on"], "2025-01-15")
        event_path.write_text(raw)
        self.cli("process-queue")
        summary = self.cli("show", old["id"], "--history")
        self.assertEqual(summary["tier"], "monthly")
        self.cli("forget", record_id)
        self.assertEqual(self.cli("search", "archive", "--history"), [])
        self.assertEqual(self.cli("search", "filenames", "--history"), [])

    def test_story_task_and_log_move_together_and_ids_are_not_reused(self):
        story = self.cli("story", "add", "Verify exports", "--done-when", "The test export opens.")
        task = self.cli("task", "add", story["id"], "Open test export")
        self.cli("story", "move", story["id"], "active")
        self.cli("log", "add", story["id"], "--task", task["id"], data={"change": "Opened the file."})
        self.cli("task", "complete", task["id"])
        self.cli("story", "move", story["id"], "closed")
        self.cli("story", "move", story["id"], "active")
        details = self.cli("story", "show", story["id"])
        self.assertEqual(details["state"], "active")
        self.assertTrue(details["tasks"][0]["complete"])
        self.assertEqual(len(self.cli("log", "tail", story["id"])), 3)
        new_task = self.cli("task", "add", story["id"], "Check a second file")
        self.assertNotEqual(task["id"], new_task["id"])

    def test_source_discovered_during_deduplication_is_forgotten_too(self):
        record_id = self.approve(self.capture())["record_id"]
        other = self.stage([{
            "id": "second", "title": "Portable exports", "lesson": "Verify exported filenames.",
            "scope": "development", "sources": ["codex:example#second-copy"],
        }])
        self.assertEqual(self.cli("import-payload", other)["entries"][0]["status"], "duplicate")
        self.cli("forget", record_id)
        self.assertEqual(json.loads(Path(other).read_text())["entries"], [])
        self.assertEqual(self.cli("capture", data={
            "title": "Portable exports", "lesson": "Verify exported filenames.",
            "scope": "development", "sources": ["codex:example#second-copy"],
        })["status"], "revoked")

    def test_queue_processing_recovers_from_an_interrupted_publication(self):
        event_id = self.capture()
        revision = self.cli("review", "show", event_id)["revision"]
        self.interrupt_publication = True
        self.cli("review", "approve", event_id, "--revision", revision, success=False)
        self.assertEqual(self.cli("status")["pending_publications"], 1)
        self.interrupt_publication = False
        outcomes = self.cli("process-queue")["processed"]
        self.assertEqual([item["status"] for item in outcomes], ["published"])
        self.assertEqual(self.cli("process-queue")["processed"], [])
        self.assertEqual(len(self.cli("search", "filenames")), 1)

    def test_newer_markdown_edit_invalidates_a_correction_approval(self):
        record_id = self.approve(self.capture())["record_id"]
        correction = self.capture("Portable exports", "Check the export name.",
                                  record_id=record_id, sources=["codex:example#newer"])
        revision = self.cli("review", "show", correction)["revision"]
        record_path = self.root / self.cli("show", record_id)["path"]
        record_path.write_text(record_path.read_text().replace("Verify exported filenames.", "Keep this direct edit."))
        decision = self.cli("review", "approve", correction, "--revision", revision)
        self.assertEqual(decision["status"], "needs_review")
        self.assertNotEqual(decision["revision"], revision)
        self.assertEqual(self.cli("show", record_id)["body"], "Keep this direct edit.")

    def test_expired_review_clears_text_and_preserves_a_count(self):
        event_id = self.capture()
        path = self.root / "store/queue" / f"{event_id}.json"
        queued = json.loads(path.read_text())
        queued["review_until"] = "2000-01-01T00:00:00+00:00"
        path.write_text(json.dumps(queued))
        self.assertEqual(self.cli("status")["expired"], 1)
        self.assertFalse(path.exists())
        self.assertNotIn("Verify", (self.root / "store/state/outcomes.json").read_text())

    def test_after_action_review_stays_in_history_and_has_a_stable_group_link(self):
        event = self.capture("Release review", "The output path was unexpected.", kind="after_action", group="releases")
        knowledge = self.root / "store/knowledge"
        (knowledge / "README.md").write_text(
            "# Knowledge\n\nOpen a record ID with `waystone show` and the relevant request context.\n\n"
            "## Development\n"
        )
        review_id = self.approve(event)["record_id"]
        self.assertEqual(self.cli("search", "unexpected"), [])
        self.assertEqual(self.cli("show", review_id, "--history")["tier"], "recent")
        self.assertIn(review_id, self.cli("route", "--group", "releases")["markdown"])
        self.assertIn("route --group releases", self.cli("route")["markdown"])
        self.assertFalse((knowledge / "history/groups").exists())
        self.assertFalse((knowledge / "routes.md").exists())
        self.cli("process-queue")
        self.assertFalse((knowledge / "README.md").exists())

    def test_project_name_as_the_subject_is_inferred_but_comparison_asks(self):
        self.catalog()
        event = self.cli("capture", data={
            "title": "Cedar deployment", "lesson": "Build the release bundle.",
            "sources": ["codex:example#cedar"],
        })["event_id"]
        self.assertEqual(self.cli("review", "show", event)["scope"], "projects/cedar")
        compared = self.cli("search", "Compare Cedar and Orchid deployments")
        self.assertEqual(compared["status"], "needs_clarification")
        self.assertEqual(compared["candidate_project_ids"], ["cedar", "orchid"])

    def test_time_sensitive_recall_marks_the_need_to_check_its_source(self):
        event = self.capture(time_sensitive=True)
        record_id = self.approve(event)["record_id"]
        self.assertTrue(self.cli("search", "filenames")[0]["verification_required"])
        self.assertTrue(self.cli("show", record_id)["verification_required"])

    def test_staged_symlink_cannot_import_from_outside_the_root(self):
        staging = self.root / "workspace/imports"
        staging.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as external:
            path = Path(external) / "external.json"
            path.write_text("{}")
            (staging / "outside.json").symlink_to(path)
            error = self.cli("import-payload", str(staging / "outside.json"), success=False)
            self.assertIn("Symbolic links", error)
            self.assertEqual(path.read_text(), "{}")

    def test_fts_returns_the_best_five_literal_matches_in_the_allowed_scope(self):
        self.catalog()
        for index in range(6):
            self.approve(self.capture(f"Export checklist {index}", f"Check release archive {index}.",
                                      sources=[f"example:{index}"]))
        project_only = self.capture("Export checklist", "Check release archive.",
                                    scope="projects/cedar", context={"repository": "cedar"}, sources=["example:cedar"])
        self.approve(project_only)
        results = self.cli("search", '"release archive"')
        self.assertEqual(len(results), 5)
        self.assertTrue(all(result["scope"] == "development" for result in results))
        self.assertEqual(self.cli("search", '"*"'), [])

    def test_scope_change_keeps_the_id_and_withholds_old_scope_history(self):
        self.catalog()
        record_id = self.approve(self.capture())["record_id"]
        change = self.capture("Portable exports", "Check the release bundle.",
                              record_id=record_id, sources=["codex:example#correction"])
        self.approve(change)
        self.assertTrue(self.cli("search", "filenames", "--history"))
        moved = self.cli("rescope", record_id, "projects/cedar")
        self.assertEqual(moved["scope"], "projects/cedar")
        self.assertEqual(self.cli("search", "filenames", "--history"), [])
        self.cli("show", record_id, success=False)
        cedar = '{"workspace":"/example/cedar"}'
        self.assertEqual(self.cli("show", record_id, "--context-json", cedar)["id"], record_id)

    def test_interrupted_rejection_remains_final(self):
        event = self.capture()
        revision = self.cli("review", "show", event)["revision"]
        queue = self.root / "store/queue" / f"{event}.json"
        before_unlink = queue.read_bytes()
        self.cli("review", "reject", event)
        queue.write_bytes(before_unlink)
        self.assertEqual(self.cli("review", "list"), [])
        self.cli("review", "approve", event, "--revision", revision, success=False)
        self.assertEqual(self.cli("search", "filenames"), [])

    def test_a_later_correction_waits_for_interrupted_publication(self):
        record = self.approve(self.capture())["record_id"]
        earlier = self.capture(lesson="Check zip names.", record_id=record, sources=["codex:zip"])
        revision = self.cli("review", "show", earlier)["revision"]
        self.interrupt_publication = True
        self.cli("review", "approve", earlier, "--revision", revision, success=False)
        self.cli("capture", data={
            "title": "Portable exports", "lesson": "Check signed files.", "sources": ["codex:signed"],
            "scope": "development", "record_id": record,
        }, success=False)
        self.interrupt_publication = False
        later = self.capture(lesson="Check signed files.", record_id=record, sources=["codex:signed"])
        outcome = self.approve(later)
        self.assertEqual(outcome["status"], "published")
        self.assertEqual(self.cli("process-queue")["processed"], [])
        self.assertEqual(self.cli("show", record)["body"], "Check signed files.")

    def test_project_quotes_routes_and_reimport_remain_scoped(self):
        self.catalog()
        path = self.stage([{
            "id": "scope-demo", "title": "Private archive workflow", "lesson": "Confirm the release tag.",
            "context": {"workspace": "/example/orchid/release"}, "sources": ["example:1"],
        }])
        imported = self.cli("import-payload", path)["entries"][0]
        self.approve(imported["event_id"])
        request = json.dumps({"request": "Find the wording of the sample 'project Orchid'."})
        self.assertEqual(self.cli("search", "workflow", "--context-json", request), [])
        global_routes = self.cli("route", "--context-json", '{"scope":"general"}')["markdown"]
        self.assertNotIn("Private archive workflow", global_routes)
        self.assertNotIn("orchid", global_routes.lower())
        scoped_routes = self.cli("route", "--context-json", '{"workspace":"/example/orchid"}')
        self.assertIn("Private archive workflow", scoped_routes["markdown"])
        catalog = self.root / "workspace/projects.toml"
        catalog.write_text(catalog.read_text().replace('roots = ["/example/orchid"]', 'roots = []')
                           .replace('roots = ["/example/cedar"]', 'roots = ["/example/orchid", "/example/cedar"]'))
        renamed = Path(path).with_name("copied.json")
        renamed.write_bytes(Path(path).read_bytes())
        result = self.cli("import-payload", str(renamed))["entries"][0]
        self.assertEqual((result["status"], result["scope"]), ("duplicate", "projects/orchid"))

    def test_forget_from_an_old_version_revokes_intermediate_copies_only(self):
        record = self.approve(self.capture("Versions", "Export alpha version.", sources=["example:alpha"]))["record_id"]
        independent = self.approve(self.capture("Printer settings", "Use tray two.", sources=["example:charlie"]))["record_id"]
        for edition in ("bravo", "charlie", "delta"):
            self.approve(self.capture("Versions", f"Export {edition} version.",
                                      record_id=record, sources=[f"example:{edition}"]))
        related = self.capture("Versions", "Export marked version.", record_id=record, sources=["example:marked"])
        queue = self.root / "store/queue" / f"{related}.json"
        snapshot = queue.read_bytes()
        path = Path(self.stage([{
            "id": "old-copy", "title": "Versions", "lesson": "Export charlie version.",
            "scope": "development", "sources": ["  example:charlie  "],
        }]))
        first_history = self.cli("search", "alpha", "--history")[0]["id"]
        self.cli("forget", first_history)
        self.assertEqual(json.loads(path.read_text())["entries"], [])
        self.assertEqual(self.cli("show", independent)["body"], "Use tray two.")
        queue.write_bytes(snapshot)
        self.assertNotIn(related, [entry["event_id"] for entry in self.cli("review", "list")])
        self.cli("review", "show", related, success=False)
        self.assertEqual(self.cli("capture", data={
            "title": "Versions", "lesson": "Export charlie version.", "scope": "development",
            "sources": ["example:charlie"],
        })["status"], "revoked")

    def test_forget_keeps_unrelated_monthly_history_and_future_members(self):
        def old_review(label):
            event = self.capture(label, f"Summary of {label}.", kind="after_action", sources=[f"example:{label}"])
            record = self.approve(event)["record_id"]
            found = self.cli("show", record, "--history")
            path = self.root / found["path"]
            path.write_text(path.read_text().replace(found["confirmed_on"], "2025-01-15"))
            return record

        first = old_review("First task")
        second = old_review("Second task")
        self.cli("process-queue")
        forgotten_id = self.cli("show", first, "--history")["id"]
        monthly_path = self.root / self.cli("show", first, "--history")["path"]
        archived = monthly_path.read_bytes()
        self.cli("forget", first)
        self.assertEqual(self.cli("show", second, "--history")["tier"], "monthly")
        self.cli("show", first, "--history", success=False)
        monthly_path.write_bytes(archived)
        self.assertNotIn("First task", self.cli("show", second, "--history")["body"])
        self.cli("forget", forgotten_id)
        third = old_review("Third task")
        self.cli("process-queue")
        self.assertEqual(self.cli("show", third, "--history")["tier"], "monthly")

    def test_unrelated_bad_files_do_not_block_verified_cleanup_or_work(self):
        record = self.approve(self.capture())["record_id"]
        path = Path(self.stage([{
            "id": "duplicate", "title": "Portable exports", "lesson": "Verify exported filenames.",
            "sources": ["codex:example#message-1"],
        }], name="z-affected.json"))
        malformed = path.with_name("a-unrelated.json")
        malformed.write_text("{")
        result = self.cli("forget", record)
        self.assertEqual(result["status"], "cleanup_incomplete")
        self.assertTrue(any("a-unrelated.json" in warning["path"] for warning in result["issues"]))
        self.assertEqual(json.loads(path.read_text())["entries"], [])
        story = self.cli("story", "add", "Verify a new export", "--done-when", "The test export opens.")
        (self.root / "workspace/work/backlog/u999").mkdir()
        self.assertEqual(self.cli("story", "list")[0]["id"], story["id"])
        orphan = self.root / "store/knowledge/topics/projects/unrelated/bad.md"
        orphan.parent.mkdir(parents=True)
        orphan.write_text("# An unfinished edit")
        self.assertEqual(self.cli("search", "filenames"), [])

    def test_existing_unscoped_router_is_ignored_then_cleaned(self):
        self.catalog()
        self.approve(self.capture("Private Cedar checklist", "Verify staged release builds.",
                                  scope="projects/cedar", context={"workspace": "/example/cedar"}))
        router = self.root / "store/knowledge/routes.md"
        router.write_text("# Knowledge\n\n## Projects/Cedar\n\n- Private Cedar checklist\n")
        self.assertEqual(self.cli("search", "checklist"), [])
        self.assertNotIn("Private Cedar checklist", self.cli("route")["markdown"])
        router.write_bytes(b"\xff")
        self.assertIn("scope", self.cli("route"))
        self.cli("process-queue")
        self.assertFalse(router.exists())

    def test_compaction_preserves_unreadable_month_and_keeps_other_history(self):
        def old_review(label, scope):
            event = self.capture(label, f"Summary of {label}.", kind="after_action",
                                 scope=scope, sources=[f"example:{label}"])
            record = self.approve(event)["record_id"]
            found = self.cli("show", record, "--history")
            path = self.root / found["path"]
            path.write_text(path.read_text().replace(found["confirmed_on"], "2025-01-15"))
            return record

        affected = old_review("Development task", "development")
        independent = old_review("Personal task", "personal")
        monthly = self.root / "store/knowledge/history/monthly/development/2025-01.md"
        monthly.parent.mkdir(parents=True)
        monthly.write_text("# Damaged month")
        self.cli("process-queue")
        self.assertEqual(monthly.read_text(), "# Damaged month")
        self.assertEqual(self.cli("show", affected, "--history")["tier"], "recent")
        self.assertEqual(self.cli("show", independent, "--history")["tier"], "monthly")

    def test_initial_publication_must_finish_before_a_correction_is_captured(self):
        event = self.capture()
        revision = self.cli("review", "show", event)["revision"]
        self.interrupt_publication = True
        self.cli("review", "approve", event, "--revision", revision, success=False)
        record = self.cli("search", "filenames")[0]["id"]
        self.cli("capture", data={
            "title": "Portable exports", "lesson": "Check the archive.", "scope": "development",
            "record_id": record, "sources": ["example:correction"],
        }, success=False)
        self.assertEqual(self.cli("status")["pending_publications"], 1)
