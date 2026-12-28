"""Check the client offline. Use --connect for explicit TCP reachability checks."""
import argparse
import json
import os
import socket
import subprocess
import sys
from urllib.parse import urlsplit
from install import CLIENT, CONFIG, PYTHON, read
import nats_tools


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--connect", action="store_true")
    args = parser.parse_args()
    result = {"client": (CLIENT / "SKILL.md").is_file(), "runtime": False, "nats-py": False}
    try:
        for name, info in nats_tools.provision().items():
            result[name] = info["state"] == "ready"
        if PYTHON.is_file():
            result["nats-py"] = subprocess.run(
                [str(PYTHON), "-c", "import nats.js.api"], timeout=10).returncode == 0
            result["runtime"] = subprocess.run(
                [str(PYTHON), str(CLIENT / "comm.py"), "--help"],
                stdout=subprocess.DEVNULL, timeout=10).returncode == 0
        config = read(CONFIG)
        for key in ("AC_NATS", "AC_FILES"):
            value = os.getenv(key) or config.get(key)
            result[key] = bool(value)
            if args.connect and value:
                url = urlsplit(value)
                with socket.create_connection((url.hostname, url.port), timeout=3):
                    result[key + "_reachable"] = True
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        result["error"] = type(exc).__name__
    print(json.dumps(result))
    return int("error" in result or not all(result.values()))


if __name__ == "__main__":
    sys.exit(main())
