"""Install Agent Comm and its NATS tools for local hosts or a project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import nats_tools

SOURCE = Path(__file__).resolve().parents[1]
ROOT = Path.home() / ".agent-comm"
CLIENT = ROOT / "client"
ENV = ROOT / "venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
MANIFEST = ROOT / "install.json"
CONFIG = ROOT / "config.json"
HOSTS = dict(shared=".agents", claude=".claude", codex=".codex", gemini=".gemini",
             opencode=".config/opencode", workbuddy=".workbuddy", zcode=".zcode")
BEGIN = "<!-- agent-comm:begin -->"
END = "<!-- agent-comm:end -->"
FILES = ["agents/openai.yaml", "tools/console.py", "start.sh", "fileserver.py", "webserver.py", "nats.conf",
         "web/app.css", "web/app.js", "web/index.html", "tools/nats_tools.py",
         "tools/nats-sha256.json", "comm.py", "SKILL.md", "requirements.txt", "AGENT.md.example",
         "tools/install.py", "tools/deploy.py", "tools/configure.py", "tools/doctor.py"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    tmp = Path(f.name)
    if path.exists():
        shutil.copymode(path, tmp)
    tmp.replace(path)


def save(path, data):
    write(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode())


def digest(path):
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_symlink():
            return None
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(p.relative_to(path).as_posix().encode() + b"\0")
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def replace_copy(src, dst):
    # Stage the new copy before moving a managed destination out of the way.
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        new, old = Path(tmp) / "new", Path(tmp) / "old"
        shutil.copytree(src, new, ignore=shutil.ignore_patterns("__pycache__"))
        if dst.exists():
            dst.rename(old)
        try:
            new.rename(dst)
        except OSError:
            if old.exists():
                old.rename(dst)
            raise


def prepare(data, update):
    if CLIENT.is_symlink() or ENV.is_symlink():
        raise ValueError("refusing redirected client or runtime directory")
    if CLIENT.exists() and not data.get("digest"):
        raise ValueError(f"unmanaged client at {CLIENT}")
    if CLIENT.exists() and digest(CLIENT) != data["digest"]:
        raise ValueError("installed client modified, refusing to replace")
    if CLIENT.exists() and not update and (CLIENT / "tools/console.py").is_file():
        if not PYTHON.is_file():
            raise ValueError("runtime missing, run --update from a source checkout")
        return
    if ENV.exists() and not (ENV / ".agent-comm-runtime").is_file():
        raise ValueError(f"unmanaged environment at {ENV}")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT) as work:
        stage = Path(work)
        for name in FILES:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SOURCE / name, stage / name)
        (stage / "vendor").mkdir()
        for wheel in (SOURCE / "vendor").glob("*.whl"):
            shutil.copy2(wheel, stage / "vendor")
        if not PYTHON.is_file():
            subprocess.run([sys.executable, "-m", "venv", str(ENV), "--without-pip"], check=True)
            (ENV / ".agent-comm-runtime").touch()
        # Use the bundled pure-Python wheel directly. No network or system pip needed.
        wheel, = (stage / "vendor").glob("nats_py-*.whl")
        version = (stage / "requirements.txt").read_text().strip()
        if nats_tools.checksum(wheel) != "fc7d01f68957462220d6bdce310cad1707eeb5fbd369903d84217b18ea341c0e":
            raise ValueError("nats-py wheel SHA-256 mismatch")
        if not wheel.name.startswith(version.replace("nats-py==", "nats_py-") + "-"):
            raise ValueError("vendored wheel does not match requirements.txt")
        site = Path(subprocess.check_output(
            [str(PYTHON), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
            text=True).strip())
        subprocess.run([str(PYTHON), "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); import nats.js.api",
                        str(wheel)], check=True)
        skill = stage / "SKILL.md"
        text = skill.read_text(encoding="utf-8").split("<!-- managed-runtime -->")[0].rstrip()
        skill.write_text(text + f"\n\n<!-- managed-runtime -->\n"
                         f"本机客户端使用解释器 `{PYTHON}` 和脚本 `{CLIENT / 'comm.py'}`。\n",
                         encoding="utf-8")
        replace_copy(stage, CLIENT)
        write(site / "agent_comm.pth", (str(CLIENT / "vendor" / wheel.name) + "\n").encode())
        data["digest"] = digest(CLIENT)
        save(MANIFEST, data)


def pointer(target, record, remove, dry):
    path = target / "AGENTS.md"
    if path.is_symlink():
        raise ValueError(f"refusing redirected pointer {path}")
    text = path.read_bytes().decode("utf-8") if path.exists() else ""
    block = (f"{BEGIN}\nFor authorized peer chat and file transfers, load the optional "
             "agent-comm skill at `~/.agent-comm/client/SKILL.md` if available. "
             f"Use your assigned identity.\n{END}")
    if BEGIN in text or END in text:
        if not remove and text.count(BEGIN) == text.count(END) == 1 and block in text:
            return
        if not record.get("pointer") or text.count(BEGIN) != 1 or block not in text:
            raise ValueError(f"unmanaged or edited Agent Comm block in {path}")
        before, _, after = text.partition(block)
        if record.get("separator") and not after.strip():
            before = before.removesuffix("\n")
        text = before + after.removeprefix("\n")
    elif remove:
        return
    else:
        record["created"] = not path.exists()
        record["separator"] = bool(text and not text.endswith("\n"))
        text += ("" if not text or text.endswith("\n") else "\n") + block + "\n"
    if not dry:
        if remove and record.get("created") and not text:
            path.unlink()
        else:
            write(path, text.encode())
    record["pointer"] = not remove


def kind(path, saved):
    if path.is_symlink():
        return "link" if saved == "link" and path.resolve() == CLIENT else "foreign"
    if not path.exists():
        return "missing"
    if path.is_dir() and saved and saved == digest(path):
        return "copy"
    return "foreign"


def hosts(args, target):
    if args.no_native:
        return []
    if args.host == "all":
        return [key for key, folder in HOSTS.items() if (target / folder).is_dir()]
    keys = list(dict.fromkeys(k.strip() for k in args.host.split(",")))
    if "qoder" in keys:
        keys = list(dict.fromkeys("shared" if k == "qoder" else k for k in keys))
    if any(k not in HOSTS for k in keys):
        raise ValueError("unknown host, choose " + ", ".join(HOSTS))
    return keys


def execute(args):
    project = args.target is not None
    target = args.target.expanduser().resolve() if project else Path.home()
    if not target.is_dir():
        raise ValueError(f"missing target {target}")
    scope = str(target) if project else "user"
    data = read(MANIFEST)
    scopes = data.setdefault("scopes", {})
    record = scopes.get(scope, {})
    saved = record.setdefault("hosts", {})
    report = {"scope": scope, "client": str(CLIENT), "dry_run": args.dry_run, "hosts": {}}
    if args.status or args.uninstall:
        keys = list(saved)
    else:
        keys = hosts(args, target)
    paths = {key: target / HOSTS[key] / "skills" / "agent-comm" for key in keys}
    for key, path in paths.items():
        state = kind(path, saved.get(key))
        report["hosts"][key] = state
        if state == "foreign" and not args.status:
            raise ValueError(f"refusing to change unmanaged or edited {path}")
    if not args.uninstall and (args.status or args.dry_run):
        report["nats"] = nats_tools.provision()
    if args.status:
        report["installed"] = (bool(data.get("digest")) and digest(CLIENT) == data["digest"]
                               and all(info["state"] == "ready" for info in report["nats"].values()))
        report["runtime"] = PYTHON.is_file()
        report["configured"] = all(os.getenv(k) or read(CONFIG).get(k) for k in ("AC_NATS", "AC_FILES"))
        report["pointer"] = bool(record.get("pointer") and (target / "AGENTS.md").is_file()
                                 and BEGIN in (target / "AGENTS.md").read_text(encoding="utf-8"))
        return report
    if not args.uninstall and sys.version_info < (3, 11):
        raise ValueError("Python 3.11 or newer required")
    if args.uninstall and scope not in scopes:
        report["action"] = "nothing installed in this scope"
        return report
    report["action"] = "uninstall" if args.uninstall else "update" if args.update else "install"
    if not args.uninstall and not args.dry_run:
        if project and not args.no_pointer:
            pointer(target, dict(record), False, True)
        report["nats"] = nats_tools.provision(install=True)
        prepare(data, args.update)
    if project and (record.get("pointer") if args.uninstall else not args.no_pointer):
        pointer(target, record, args.uninstall, args.dry_run)
        report["pointer"] = not args.uninstall
    if args.dry_run:
        return report
    scopes[scope] = record
    save(MANIFEST, data)
    for key, path in paths.items():
        state = report["hosts"][key]
        if args.uninstall:
            if state == "link":
                path.unlink()
            if state == "copy":
                shutil.rmtree(path)
            saved.pop(key)
            report["hosts"][key] = "removed"
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            if state == "missing" and args.mode == "link":
                try:
                    path.symlink_to(CLIENT, target_is_directory=True)
                    state = "link"
                except OSError:
                    pass
            if state != "link":
                replace_copy(CLIENT, path)
                state = "copy"
            saved[key] = "link" if state == "link" else data["digest"]
            report["hosts"][key] = state
        save(MANIFEST, data)
    if args.uninstall:
        del scopes[scope]
        if not scopes and CLIENT.is_dir() and not CLIENT.is_symlink() and data.get("digest") == digest(CLIENT):
            nats_tools.uninstall()
            shutil.rmtree(CLIENT)
            if not ENV.is_symlink() and (ENV / ".agent-comm-runtime").is_file():
                shutil.rmtree(ENV)
            MANIFEST.unlink()
            return report
    save(MANIFEST, data)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, help="project directory (default: user-level)")
    parser.add_argument("--host", "--only", default="all")
    parser.add_argument("--mode", choices=["link", "copy"], default="link")
    parser.add_argument("--no-native", action="store_true")
    parser.add_argument("--no-pointer", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    group = parser.add_mutually_exclusive_group()
    for flag in ("status", "update", "uninstall"):
        group.add_argument("--" + flag, action="store_true")
    args = parser.parse_args(argv)
    try:
        report = execute(args)
        print(json.dumps(report, ensure_ascii=False, indent=2 if args.json else None))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Agent Comm: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
