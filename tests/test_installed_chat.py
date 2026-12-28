"""Exercise two installed identities against the isolated loopback relay."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

import test_e2e as system


class InstalledChat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        system.System.setUpClass()
        cls.addClassCleanup(system.System.doClassCleanups)
        cls.home = system.System.path / "client-home"
        cls.home.mkdir()
        cls.env = {k: v for k, v in os.environ.items() if (not k.startswith("AC_") or k == "AC_NATS_ARCHIVES") and k != "PYTHONPATH"}
        cls.env.update(HOME=str(cls.home), USERPROFILE=str(cls.home))
        tools = system.ROOT / "tools"
        subprocess.run([sys.executable, tools / "install.py", "--host", "codex,claude"],
                       env=cls.env, check=True)
        relay = system.System.env
        subprocess.run([sys.executable, tools / "configure.py", "--nats", relay["AC_NATS"],
                        "--files", relay["AC_FILES"]], env=cls.env, check=True)
        subprocess.run([sys.executable, tools / "doctor.py", "--connect"], env=cls.env, check=True)

    def call(self, who, *args, line=None):
        exe = self.home / ".agent-comm" / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        folder = ".codex" if who == "dev-01" else ".claude"
        result = subprocess.check_output(
            [exe, self.home / folder / "skills/agent-comm/comm.py", "--agent", who, *args],
            env=self.env, timeout=10, input=line.encode() if line else None)
        return json.loads(result)

    def test_ac_exchange(self):
        a, b = "dev-01", "qa-01"
        for who in (a, b):
            self.call(who, "ac", line="AC join")
        sent = self.call(a, "ac", line="AC chat @qa-01 请复测 @dev-02 的修改")
        delivery = self.call(b, "ac", line="AC inbox")
        self.assertEqual(delivery["message"]["content"], "请复测 @dev-02 的修改")
        self.call(b, "ack", delivery["delivery_id"])
        self.call(b, "ac", "--sender", a, "--reply-to", sent["msg_id"], line="AC reply 通过")
        reply = self.call(a, "ac", line="AC inbox")
        self.assertEqual(reply["message"]["reply_to"], sent["msg_id"])
        self.call(a, "ack", reply["delivery_id"])

    def test_installed_chat(self):
        a, b = "dev-01", "qa-01"
        for who in (a, b):
            args = (who, "subscribe", f"agent.{who}.inbox", f"inbox-{who}")
            self.assertEqual(self.call(*args)["created"], self.call(*args)["created"])
        source = self.home / "test.txt"
        source.write_text("hello")
        sent = self.call(a, "ac", line=f"AC file @{b} {source}")
        delivery = self.call(b, "receive", f"inbox-{b}", "--wait", "1")
        self.assertEqual(delivery["message"]["msg_id"], sent["msg_id"])
        self.call(b, "ack", delivery["delivery_id"])
        f = delivery["message"]["files"][0]
        dest = self.home / "received.txt"
        self.call(b, "download", f["file_id"], dest, "--sha256", f["sha256"], "--size", str(f["size"]))
        self.assertEqual(source.read_bytes(), dest.read_bytes())


if __name__ == "__main__":
    unittest.main()
