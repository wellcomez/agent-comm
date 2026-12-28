"""Private lifecycle operations for the Agent Comm skill."""
import argparse
import asyncio
from contextlib import contextmanager, ExitStack
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

from install import CLIENT, CONFIG, PYTHON, ROOT, read, save
import nats_tools

HOST = "127.0.0.1"
STATE = ROOT / "console.json"
RELAY = ROOT / "relay"


def check():
    state = read(STATE)
    if not state:
        return None
    conn = http.client.HTTPConnection(HOST, state["port"], timeout=1)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        if (response.status == 200 and response.getheader("X-Console-Instance") == state["id"]
                and b"Agent Comm" in response.read(4096)):
            return {"running": True, "url": f"http://{HOST}:{state['port']}/", "local": state["local"],
                    "connected": response.getheader("X-Relay-Connected") == "1"}
    except (OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return None


@contextmanager
def exclusive():
    # Only one controller may use this user's relay storage at a time.
    with (ROOT / "console.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def stop_child(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def start_local(stack, cfg):
    import fileserver

    info = nats_tools.provision()["nats-server"]
    if info["state"] != "ready":
        raise ValueError("NATS Server needs repair")
    RELAY.mkdir(mode=0o700, exist_ok=True)
    file_port = urlsplit(cfg.get("AC_FILES", "")).port or 0
    files = stack.enter_context(ThreadingHTTPServer((HOST, file_port), fileserver.Handler))
    files.root = RELAY / "files"
    files.root.mkdir(exist_ok=True)
    files.limit = 4 * 1024**3
    threading.Thread(target=files.serve_forever, daemon=True).start()
    stack.callback(files.shutdown)
    port = urlsplit(cfg.get("AC_NATS", "")).port
    if not port:
        with socket.socket() as s:
            s.bind((HOST, 0))
            port = s.getsockname()[1]
    cfg = {"AC_NATS": f"nats://{HOST}:{port}", "AC_FILES": f"http://{HOST}:{files.server_port}",
           "local": True}
    os.environ.update(AC_NATS=cfg["AC_NATS"], AC_FILES=cfg["AC_FILES"])
    proc = subprocess.Popen([info["path"], "-c", CLIENT / "nats.conf", "-a", HOST, "-p", str(port)],
                            cwd=RELAY)
    stack.callback(stop_child, proc)
    for _ in range(60):
        if proc.poll() is not None:
            raise RuntimeError("local message service failed to start")
        try:
            with socket.create_connection((HOST, port), timeout=.25):
                break
        except OSError:
            time.sleep(.1)
    else:
        raise RuntimeError("local message service timed out")
    if proc.poll() is not None:
        raise RuntimeError("local message service stopped")
    subprocess.run([PYTHON, CLIENT / "comm.py", "init"], check=True, timeout=10)
    return proc, cfg


def serve():
    os.umask(0o077)
    sys.path.insert(0, str(CLIENT))
    with exclusive(), ExitStack() as stack:
        stack.callback(STATE.unlink, missing_ok=True)
        cfg = read(CONFIG)
        local = (not cfg or cfg.get("local") is True) and not any(
            os.getenv(key) for key in ("AC_NATS", "AC_FILES"))
        broker = None
        if local:
            broker, cfg = start_local(stack, cfg)
        elif not all(os.getenv(k) or cfg.get(k) for k in ("AC_NATS", "AC_FILES")):
            raise ValueError("incomplete relay configuration")
        import webserver

        instance = secrets.token_hex(16)

        class ConsoleHandler(webserver.Handler):
            def end_headers(self):
                self.send_header("X-Console-Instance", instance)
                self.send_header("X-Relay-Connected", str(int(webserver.live["connected"])))
                super().end_headers()

        webserver.initialize()
        server = stack.enter_context(ThreadingHTTPServer((HOST, 0), ConsoleHandler))
        server.timeout = .25
        threading.Thread(target=lambda: asyncio.run(webserver.mirror()), daemon=True).start()
        for _ in range(100):
            if webserver.live["connected"]:
                break
            time.sleep(.1)
        else:
            raise RuntimeError("cannot reach message service")
        if local:
            save(CONFIG, cfg)
        save(STATE, {"id": instance, "port": server.server_port, "local": local})
        stop = ROOT / ("stop-" + instance)
        try:
            while not stop.exists() and (broker is None or broker.poll() is None):
                server.handle_request()
        finally:
            stop.unlink(missing_ok=True)


def control(action):
    info = check()
    if action == "status":
        return info or {"running": False}
    if action == "stop":
        if not info:
            return {"running": False}
        instance = read(STATE)["id"]
        (ROOT / ("stop-" + instance)).touch()
        for _ in range(100):
            if not STATE.exists():
                try:
                    with exclusive():
                        return {"running": False}
                except OSError:
                    pass
            time.sleep(.1)
        raise RuntimeError("shutdown timed out")
    if info:
        return info
    if not PYTHON.is_file() or not (CLIENT / "tools/console.py").is_file():
        raise RuntimeError("Agent Comm installation required")
    if os.name != "nt":
        os.umask(0o077)
    flags = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS}
             if os.name == "nt" else {"start_new_session": True})
    with (ROOT / "console.log").open("ab") as log:
        proc = subprocess.Popen([PYTHON, CLIENT / "tools/console.py", "serve"], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log, **flags)
    for _ in range(300):
        info = check()
        if info:
            return info
        if proc.poll() is not None:
            break
        time.sleep(.1)
    raise RuntimeError("console not ready, check ~/.agent-comm/console.log")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["open", "status", "stop", "serve"])
    action = parser.parse_args().action
    if action == "serve":
        serve()
    else:
        try:
            print(json.dumps(control(action)))
        except (OSError, RuntimeError, ValueError) as exc:
            sys.exit(str(exc))
