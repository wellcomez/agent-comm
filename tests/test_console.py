"""Run the installed skill with an occupied web port and no service configuration."""
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


class Console(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="chat console ")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.base = home / ".agent-comm"
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("AC_") or k == "AC_NATS_ARCHIVES"}
        self.env.update(HOME=str(home), USERPROFILE=str(home), AC_WEB_PORT="8080")
        subprocess.run([sys.executable, ROOT / "tools/install.py", "--host", "codex"],
                       check=True, cwd=home, env=self.env, capture_output=True)
        self.skill = home / ".codex/skills/agent-comm"
        self.assertTrue((self.skill / "agents/openai.yaml").exists())
        self.addCleanup(self.run_action, "stop")

    def run_action(self, action):
        result = subprocess.run([sys.executable, self.skill / "tools/console.py", action],
                                env=self.env, cwd=self.base.parent, text=True,
                                capture_output=True, timeout=45)
        if result.returncode:
            log = self.base / "console.log"
            self.fail(result.stderr + (log.read_text()[-2000:] if log.exists() else ""))
        return json.loads(result.stdout)

    def test_busy_port(self):
        with socket.socket() as occupied:
            try:
                occupied.bind(("127.0.0.1", 8080))
                occupied.listen()
            except OSError as exc:
                if exc.errno not in (98, 48, 10048):
                    raise
            self.assertFalse(self.run_action("status")["running"])
            result = self.run_action("open")
            url = urlsplit(result["url"])
            self.assertTrue(result["local"] and result["connected"])
            self.assertNotEqual(url.port, 8080)
            self.assertEqual(url.hostname, "127.0.0.1")
            self.assertEqual(self.run_action("open"), result)
            self.assertEqual(self.run_action("status"), result)
            conn = http.client.HTTPConnection(url.hostname, url.port, timeout=3)
            try:
                for resource in ("/", "/app.js", "/app.css", "/api/history"):
                    conn.request("GET", resource)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertTrue(response.read())
            finally:
                conn.close()
            self.assertFalse(self.run_action("stop")["running"])
            self.assertFalse(self.run_action("status")["running"])
            self.assertTrue(self.run_action("open")["connected"])
            self.assertFalse(self.run_action("stop")["running"])
            self.assertTrue((self.base / "relay/store").is_dir())
            if occupied.getsockname()[1]:
                self.assertEqual(occupied.getsockname()[1], 8080)


if __name__ == "__main__":
    unittest.main()
