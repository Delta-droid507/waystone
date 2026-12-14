import json
import sqlite3
import unittest

import test_cli


class LeanWorkflow(unittest.TestCase):
    setUp = test_cli.WaystoneCLI.setUp
    cli = test_cli.WaystoneCLI.cli
    capture = test_cli.WaystoneCLI.capture
    approve = test_cli.WaystoneCLI.approve
    catalog = test_cli.WaystoneCLI.catalog

    def test_knowledge_lifecycle_needs_no_work_tracking(self):
        topic = self.approve(self.capture())["record_id"]
        initial = self.cli("show", topic)
        self.assertNotIn("story_id", initial)
        self.assertEqual(self.cli("recall", "Export filenames")["lessons"][0]["id"], topic)
        correction = self.capture(lesson="Check portable filenames twice.", record_id=topic,
                                  sources=["codex:revised"])
        self.assertEqual(self.approve(correction)["record_id"], topic)
        self.assertEqual(self.cli("show", topic)["body"], "Check portable filenames twice.")
        self.assertEqual(self.cli("forget", topic)["status"], "forgotten")
        self.cli("show", topic, success=False)
        self.assertFalse((self.root / "workspace/work").exists())
        self.assertEqual(self.cli("story", "list"), [])

    def test_late_materialization_and_legacy_index_fallback(self):
        topic = self.approve(self.capture())["record_id"]
        index = self.root / "store/state/search.sqlite3"
        self.assertFalse(index.exists())
        self.assertFalse((self.root / "store/knowledge/routes.md").exists())
        self.assertEqual(self.cli("search", "filenames")[0]["id"], topic)
        self.assertEqual(self.cli("recall", "filename")["lessons"][0]["id"], topic)
        self.assertFalse(self.cli("search", "filename"))
        self.assertFalse(index.exists())
        self.cli("rebuild")
        with sqlite3.connect(index) as db:
            db.execute("PRAGMA user_version=0")
            db.execute("DROP TABLE memory_stemmed")
        self.assertEqual(self.cli("status")["index"], "stale")
        self.assertEqual(self.cli("recall", "filename")["lessons"][0]["id"], topic)
        self.assertEqual(self.cli("search", "filenames")[0]["id"], topic)
        self.cli("rebuild")
        self.assertEqual(self.cli("status")["index"], "current")
        self.assertEqual(self.cli("recall", "filename")["lessons"][0]["id"], topic)

    def test_history_view_obeys_project_scope_and_forget(self):
        self.catalog()
        context = json.dumps({"workspace": "/example/orchid"})
        event = self.capture("Staging history", "The private delivery worked.", kind="after_action",
                             group="ships", scope="projects/orchid", context={"workspace": "/example/orchid"})
        topic = self.approve(event)["record_id"]
        self.assertIn(topic, self.cli("route", "--group", "ships", "--context-json", context)["markdown"])
        self.assertNotIn(topic, self.cli("route", "--group", "ships")["markdown"])
        self.cli("forget", topic)
        self.assertNotIn(topic, self.cli("route", "--group", "ships", "--context-json", context)["markdown"])

    def test_publication_does_not_depend_on_view_or_index_creation(self):
        event = self.capture()
        obstruction = self.root / "store/state/search.rebuild.sqlite3"
        obstruction.mkdir()
        topic = self.approve(event)["record_id"]
        self.assertTrue(obstruction.is_dir())
        self.assertEqual(self.cli("search", "filenames")[0]["id"], topic)
        self.assertIn(topic, self.cli("route")["markdown"])
        self.assertFalse((self.root / "store/knowledge/routes.md").exists())
