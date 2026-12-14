import json
import tomllib
import unittest

import test_cli


class Integration(unittest.TestCase):
    setUp = test_cli.WaystoneCLI.setUp
    cli = test_cli.WaystoneCLI.cli

    def test_render_two_dedicated_roles_and_one_quiet_timer(self):
        files = self.cli("integration")
        self.assertEqual(len(files), 5)
        for role, nickname in (("waystone_writer", "waystone writer"), ("waystone_retrieval", "waystone recall")):
            agent = tomllib.loads(files[role + ".toml"])
            self.assertEqual(agent["name"], role)
            self.assertEqual(agent["nickname_candidates"], [nickname])
            self.assertIn(str(self.root), agent["developer_instructions"])
            self.assertIn("Do not delegate", agent["developer_instructions"])
        self.assertIn("capture", files["waystone_writer.toml"])
        self.assertIn("show", files["waystone_retrieval.toml"])
        hooks = json.loads(files["hooks.json"])["hooks"]
        messages = {event: groups[0]["hooks"][0].get("statusMessage") for event, groups in hooks.items()}
        self.assertEqual(messages, {
            "UserPromptSubmit": "Waystone · Start",
            "Stop": "Waystone · Finish",
            "Interrupt": "Waystone · Interrupt",
        })
        service = files["waystone.service"]
        self.assertIn(str(self.root / ".venv/bin/waystone"), service)
        self.assertIn("--root " + str(self.root) + " process-queue --worker", service)
        self.assertIn("StandardOutput=null", service)
        self.assertIn("Persistent=true", files["waystone.timer"])

    def test_scoped_retrieval_needs_only_read_access_after_setup(self):
        import sys
        from unittest.mock import patch
        with patch.object(sys, "path", [str(test_cli.REPOSITORY), *sys.path]):
            from src.store import Store
        self.cli("mode", "review-only")
        store = Store(self.root)
        with patch.object(store, "initialize", side_effect=AssertionError("write during recall")):
            with store.lock(recall=True):
                pass

    def test_editable_package_uses_flat_source_directory(self):
        package = tomllib.loads((test_cli.REPOSITORY / "pyproject.toml").read_text())
        self.assertEqual(package["tool"]["setuptools"]["package-dir"]["waystone"], "src")
        self.assertTrue((test_cli.REPOSITORY / "src/cli.py").is_file())
