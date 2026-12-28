"""No network or real services. Exercise release selection and failure paths."""
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nats_tools as tools


class Downloads(unittest.TestCase):
    def test_platforms(self):
        for system in ("linux", "darwin", "windows"):
            for arch in ("amd64", "arm64"):
                packages = tools.packages(f"{system}-{arch}")
                self.assertEqual(set(packages), {"nats", "nats-server"})
                for spec in packages.values():
                    self.assertEqual(spec["exe"].endswith(".exe"), system == "windows")
                    self.assertRegex(spec["sha256"], "^[0-9a-f]{64}$")
                    self.assertTrue(spec["url"].startswith("https://github.com/nats-io/"))
        with self.assertRaises(ValueError):
            tools.packages("unknown-cpu")

    def test_corrupt_download_rejected(self):
        response = io.BytesIO(b"broken")
        response.geturl = lambda: "https://github.com/invalid"
        spec = tools.packages("linux-amd64")["nats"]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, AC_NATS_ARCHIVES=""), \
             mock.patch("urllib.request.urlopen", return_value=response):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                tools.unpack(spec, Path(tmp))
            self.assertFalse((Path(tmp) / "nats").exists())

    def test_no_partial_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "nats-server"
            first.write_bytes(b"one")
            with mock.patch.multiple(tools, ROOT=root, BIN=root / "bin", MANIFEST=root / "bin/manifest"), \
                 mock.patch.object(tools, "unpack", side_effect=[first, OSError("unreachable")]):
                with self.assertRaisesRegex(ValueError, "unreachable"):
                    tools.provision(True)
                self.assertEqual(list((root / "bin").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
