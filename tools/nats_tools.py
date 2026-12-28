"""Install both NATS release binaries from pinned, verified archives."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = Path.home() / ".agent-comm"
BIN = ROOT / "bin"
MANIFEST = BIN / "nats-tools.json"
CHECKSUMS = json.loads(Path(__file__).with_name("nats-sha256.json").read_text())
TOOLS = {"nats-server": ("nats-server", "2.12.4"), "nats": ("natscli", "0.5.2")}


def platform_key():
    arch = platform.machine().lower()
    arch = {"x86_64": "amd64", "aarch64": "arm64", "armv7l": "arm7",
            "armv6l": "arm6", "x86": "386", "i386": "386", "i686": "386"}.get(arch, arch)
    return f"{platform.system().lower()}-{arch}"


def packages(key):
    result = {}
    for name, (repo, version) in TOOLS.items():
        win = key.startswith("windows-")
        ext = ".zip" if name == "nats" or win else ".tar.gz"
        tag = "v" + version
        base = f"{name}-{tag if name == 'nats-server' else version}-{key}"
        filename = base + ext
        if filename not in CHECKSUMS:
            raise ValueError(f"no verified {name} release for {key}")
        exe = name + (".exe" if win else "")
        result[name] = {"version": version, "filename": filename,
                        "url": f"https://github.com/nats-io/{repo}/releases/download/{tag}/{filename}",
                        "sha256": CHECKSUMS[filename], "member": f"{base}/{exe}", "exe": exe}
    return result


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def unpack(spec, work):
    archive = work / spec["filename"]
    offline = os.getenv("AC_NATS_ARCHIVES")
    if offline:
        archive = Path(offline).expanduser() / spec["filename"]
    else:
        with urllib.request.urlopen(spec["url"], timeout=45) as response, archive.open("wb") as f:
            if not response.geturl().startswith("https://"):
                raise ValueError("insecure NATS download redirect")
            shutil.copyfileobj(response, f)
    if checksum(archive) != spec["sha256"]:
        raise ValueError(f"SHA-256 mismatch for {archive.name}")
    # Never extract archive-supplied paths, links or other files.
    exe = work / spec["exe"]
    member = spec["member"]
    with exe.open("xb") as dst:
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as z, z.open(member) as src:
                shutil.copyfileobj(src, dst)
        else:
            with tarfile.open(archive, "r:gz") as t:
                info = t.getmember(member)
                if not info.isfile():
                    raise ValueError(f"invalid release member {member}")
                with t.extractfile(info) as src:
                    shutil.copyfileobj(src, dst)
    exe.chmod(0o755)
    version = subprocess.check_output([str(exe), "--version"], text=True,
                                      stderr=subprocess.STDOUT, timeout=10)
    if spec["version"] not in version:
        raise ValueError(f"unexpected {exe.name} version")
    return exe


def provision(install=False):
    if BIN.is_symlink() or MANIFEST.is_symlink():
        raise ValueError("refusing redirected NATS installation")
    records = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    specs = packages(platform_key())
    report = {}
    pending = []
    for name, spec in specs.items():
        path = BIN / spec["exe"]
        record = records.get(name, {})
        managed = record.get("exe") == path.name
        if path.is_symlink() or (path.exists() and not managed):
            state = "foreign"
        elif not path.is_file():
            state = "missing"
        elif (spec["sha256"] == record.get("archive") and os.access(path, os.X_OK)
              and checksum(path) == record.get("binary")):
            state = "ready"
        else:
            state = "needs-repair"
        report[name] = {"path": str(path), "version": spec["version"], "state": state}
        if install and state == "foreign":
            raise ValueError(f"refusing to overwrite unmanaged {path}")
        if state != "ready":
            pending.append(name)
    if not install or not pending:
        return report
    ROOT.mkdir(mode=0o700, exist_ok=True)
    BIN.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BIN) as tmp:
        work = Path(tmp)
        staged = {}
        for name in pending:
            try:
                staged[name] = unpack(specs[name], work)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError,
                    zipfile.BadZipFile, tarfile.TarError) as exc:
                raise ValueError(f"{name} install failed ({specs[name]['url']}): {exc}") from exc
        for name, exe in staged.items():
            records[name] = {"archive": specs[name]["sha256"], "exe": exe.name,
                             "binary": checksum(exe)}
            exe.replace(BIN / exe.name)
            report[name]["state"] = "installed"
            manifest = work / "manifest"
            manifest.write_text(json.dumps(records, indent=2), encoding="utf-8")
            manifest.replace(MANIFEST)
    return report


def uninstall():
    if BIN.is_symlink() or MANIFEST.is_symlink() or not MANIFEST.is_file():
        return
    records = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for name in TOOLS:
        record = records.get(name, {})
        if record.get("exe") not in (name, name + ".exe"):
            continue
        path = BIN / record["exe"]
        if path.is_file() and not path.is_symlink() and checksum(path) == record["binary"]:
            path.unlink()
    MANIFEST.unlink()
    if not any(BIN.iterdir()):
        BIN.rmdir()


if __name__ == "__main__":
    try:
        parser = argparse.ArgumentParser(description=__doc__)
        actions = parser.add_mutually_exclusive_group()
        actions.add_argument("--path", choices=TOOLS, help="resolve a verified executable without downloading")
        actions.add_argument("--cli", nargs=argparse.REMAINDER, help="run the installed NATS CLI")
        args = parser.parse_args()
        if args.path or args.cli is not None:
            name = args.path or "nats"
            info = provision()[name]
            if info["state"] != "ready":
                sys.exit(f"{name} unavailable. Run the Agent Comm installer again.")
            if args.cli is not None:
                sys.exit(subprocess.call([info["path"], *args.cli]))
            print(info["path"])
        else:
            print(json.dumps(provision(install=True)))
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
