"""Save relay endpoints for this user. Never store a shared agent ID."""
import argparse
import sys
from urllib.parse import urlsplit

from install import CONFIG, save


def endpoint(value, scheme):
    url = urlsplit(value)
    if (url.scheme != scheme or not url.hostname or not url.port or url.username is not None
            or url.path not in ("", "/") or url.query or url.fragment
            or any(c.isspace() for c in value)):
        raise ValueError(f"expected {scheme}://host:port without credentials")
    return value.rstrip("/")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--nats", required=True)
    p.add_argument("--files", required=True)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    try:
        cfg = {"AC_NATS": endpoint(args.nats, "nats"), "AC_FILES": endpoint(args.files, "http")}
        if not args.dry_run:
            save(CONFIG, cfg)
        print("Validated" if args.dry_run else f"Saved {CONFIG}")
        return 0
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
