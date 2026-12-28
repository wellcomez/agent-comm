"""Verify how literal inbox commands map to the established transport."""
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import comm


def parse(line, *options):
    with patch.object(sys, "argv", ["comm", "--agent", "A", "ac", *options]), \
         patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(line.encode()))):
        return comm.cli()


class Commands(unittest.TestCase):
    def test_chat(self):
        body = "--file private.txt @B\nAC chat @C hello"
        args = parse("ac CHAT @Dev-01 " + body)
        self.assertEqual((args.cmd, args.subject, args.content), ("send", "agent.Dev-01.inbox", body))
        self.assertEqual(args.file, [])

    def test_missing(self):
        for line in ("AC chat @B", "AC chat Bob abc", "AC reply ok", "AC chat @B.x hey",
                     "AC file @B missing.png", "AC join B", "AC typo @B hey"):
            with self.assertRaises(ValueError):
                parse(line)

    def test_routes(self):
        self.assertEqual(parse("AC inbox").consumer, "inbox-A")
        self.assertEqual(parse("AC join").subject, "agent.A.inbox")
        reply = parse("AC reply 知道了", "--sender", "B", "--reply-to", "123")
        self.assertEqual((reply.subject, reply.reply_to), ("agent.B.inbox", "123"))
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "项目 截图.png"
            file.touch()
            self.assertEqual(parse(f"AC file @QA {file}").file, [str(file)])


if __name__ == "__main__":
    unittest.main()
