"""Isolated home tests. Set AC_NATS_ARCHIVES to run offline."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Installation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="agent comm ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if (not k.startswith("AC_") or k == "AC_NATS_ARCHIVES")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home))
        self.root = self.home / ".agent-comm"
        self.project = self.home / "project"
        self.project.mkdir()
        self.entry = self.home / ".codex/skills/agent-comm"

    def call(self, tool, *args, fail=False):
        result = subprocess.run([sys.executable, ROOT / "tools" / (tool + ".py"), *args],
                                cwd=self.home, env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, int(fail), result.stderr)
        return result.stdout

    def test_lifecycle(self):
        args = ["--host", "codex,claude"]
        self.call("install", *args, "--dry-run")
        self.assertFalse(self.root.exists())
        first = json.loads(self.call("install", *args))
        second = json.loads(self.call("install", *args))
        for name in ("nats", "nats-server"):
            self.assertEqual(first["nats"][name]["state"], "installed")
            self.assertEqual(second["nats"][name]["state"], "ready")
            self.assertTrue(Path(first["nats"][name]["path"]).is_file())
        self.assertTrue((self.root / "client/start.sh").is_file())
        locator = self.root / "client/tools/nats_tools.py"
        cli = subprocess.check_output([sys.executable, locator, "--cli", "--version"],
                                      env=self.env, cwd=self.project, text=True)
        self.assertIn(first["nats"]["nats"]["version"], cli)
        damaged = self.home / "damaged"
        damaged.write_bytes(b"broken")
        damaged.replace(second["nats"]["nats"]["path"])
        self.assertFalse(json.loads(self.call("install", "--status"))["installed"])
        repair = json.loads(self.call("install", *args))
        self.assertEqual(repair["nats"]["nats"]["state"], "installed")
        self.assertEqual(repair["nats"]["nats-server"]["state"], "ready")
        self.assertTrue((self.entry / "SKILL.md").is_file())
        self.assertFalse((self.root / "client/nats-server").exists())
        self.call("doctor", fail=True)
        self.call("configure", "--nats", "nats://localhost:4222", "--files", "http://localhost:8787")
        self.call("doctor")
        state = self.root / "state.db"
        state.write_bytes(b"untouched")
        self.call("install", *args, "--update")
        self.assertTrue(json.loads(self.call("install", "--status"))["installed"])
        self.call("install", "--uninstall")
        self.assertTrue((self.root / "config.json").exists())
        self.assertEqual(state.read_bytes(), b"untouched")
        self.assertFalse((self.root / "bin").exists())
        self.assertFalse(self.entry.is_symlink() or self.entry.exists())

    def test_project(self):
        args = ["--target", self.project, "--only", "claude"]
        rules = self.project / "AGENTS.md"
        original = b"existing\r\n<!-- iam:begin -->\r\n<!-- iam:end -->\r\n"
        rules.write_bytes(original)
        self.call("install", "--host", "codex")
        self.call("deploy", *args)
        self.call("deploy", *args)
        self.assertEqual(rules.read_text().count("agent-comm:begin"), 1)
        self.assertFalse((self.project / ".codex").exists())
        self.call("install", "--uninstall")
        self.assertTrue((self.project / ".claude/skills/agent-comm/comm.py").is_file())
        self.call("deploy", *args, "--uninstall")
        self.assertEqual(rules.read_bytes(), original)
        self.assertFalse((self.root / "client").exists())

    def test_conflict(self):
        self.call("install", "--host", "codex", "--mode", "copy")
        entry = self.entry / "SKILL.md"
        entry.write_text("edited")
        self.call("install", "--uninstall", fail=True)
        self.assertEqual(entry.read_text(), "edited")

    def test_foreign(self):
        self.entry.mkdir(parents=True)
        self.call("install", "--host", "codex", fail=True)
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
