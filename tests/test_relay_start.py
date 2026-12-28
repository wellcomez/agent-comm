"""Opt-in smoke test for the installed Bash launcher on loopback."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.getenv("AC_TEST_RELAY") == "1" and shutil.which("bash"), "set AC_TEST_RELAY=1")
class Relay(unittest.TestCase):
    def test_start_outside_checkout(self):
        with tempfile.TemporaryDirectory(prefix="agent comm relay ") as tmp:
            home = Path(tmp)
            env = dict(HOME=tmp, PATH=os.environ["PATH"], PYTHONDONTWRITEBYTECODE="1")
            for key in ("AC_NATS_ARCHIVES", "HTTPS_PROXY", "https_proxy", "SSL_CERT_FILE"):
                if key in os.environ:
                    env[key] = os.environ[key]
            for port in (4222, 8787, 8080):
                with socket.socket() as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    try:
                        s.bind(("127.0.0.1", port))
                    except OSError as exc:
                        self.skipTest(str(exc))
            def run(*args):
                return subprocess.check_output(args, cwd=tmp, env=env, timeout=150, text=True)
            report = json.loads(run(sys.executable, ROOT / "tools/install.py", "--host", "codex"))
            self.assertEqual(report["nats"]["nats-server"]["state"], "installed")
            self.assertEqual(report["nats"]["nats"]["state"], "installed")
            base = home / ".agent-comm"
            skill = home / ".codex/skills/agent-comm"
            with (home / "relay.log").open("w") as log:
                proc = subprocess.Popen(["bash", skill / "start.sh"], cwd=tmp, env=env,
                                        stdout=log, stderr=subprocess.STDOUT)
                try:
                    for _ in range(100):
                        output = (home / "relay.log").read_text()
                        if proc.poll() is not None or "ready on" in output:
                            break
                        time.sleep(0.1)
                    self.assertIn("ready on", output, output)
                    self.assertIsNone(proc.poll(), output)
                    self.assertTrue((base / "relay/store").is_dir(), output)
                    self.assertTrue((base / "relay/files").is_dir(), output)
                    run(sys.executable, skill / "tools/nats_tools.py", "--cli", "--server",
                        "nats://127.0.0.1:4222", "pub", "local.smoke", "ok")
                    py = base / "venv/bin/python"
                    def chat(who, *args):
                        return json.loads(run(py, skill / "comm.py", "--agent", who, *args))
                    chat("B", "subscribe", "agent.B.inbox", "inbox-B")
                    sent = chat("A", "send", "agent.B.inbox", "ok")
                    delivery = chat("B", "receive", "inbox-B", "--wait", "1")
                    self.assertEqual(delivery["message"]["msg_id"], sent["msg_id"])
                    chat("B", "ack", delivery["delivery_id"])
                finally:
                    proc.terminate()
                    proc.wait(timeout=12)
            run(sys.executable, ROOT / "tools/install.py", "--uninstall")
            self.assertTrue((base / "relay/store").is_dir())


if __name__ == "__main__":
    unittest.main()
