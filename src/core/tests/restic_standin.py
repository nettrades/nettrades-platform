#!/usr/bin/env python3
"""A stand-in for restic, for test_backup_console.py: the few commands that
scripts/backup-console.py uses, on a folder, with restic's own words when they
fail. For any other place it says what is in the file `says` beside it.

With NETTRADES_TEST_RESTIC=/usr/bin/restic the same tests use the real one."""

import json
import os
import sys
from pathlib import Path


def fail(text):
    sys.exit(f"Fatal: {text}")


def main(args):
    place = os.environ["RESTIC_REPOSITORY"]
    asked = Path(__file__).with_name("asked")
    with open(asked, "a") as f:
        f.write(json.dumps({"args": args, "env": dict(os.environ)}) + "\n")
    if not place.startswith("/"):
        fail(Path(__file__).with_name("says").read_text())
    config, kept = Path(place, "config"), Path(place, "kept.json")
    password = os.environ["RESTIC_PASSWORD"]
    args = [a for a in args if a != "--no-cache"]
    if args == ["init"]:
        config.write_text(password)
        kept.write_text("[]")
        return
    if not config.exists():
        fail(
            f"repository does not exist: unable to open config file: stat {config}:"
            f" no such file or directory\nIs there a repository at the following"
            f" location?\n{place}"
        )
    if config.read_text() != password:
        fail("wrong password or no key found")
    there = json.loads(kept.read_text())
    if args[0] == "backup":
        if Path(place, "full").exists():
            fail("unable to save snapshot: write: no space left on device")
        tag = args[args.index("--tag") + 1]
        there.append({"id": f"s{len(there)}", "tag": tag, "text": sys.stdin.read()})
    elif args[0] == "dump":
        tag = args[args.index("--tag") + 1]
        print([s for s in there if s["tag"] == tag][-1]["text"], end="")
    elif args[0] == "snapshots":
        tag = args[args.index("--tag") + 1]
        print(json.dumps([{"id": s["id"]} for s in there if s["tag"] == tag]))
    elif args[0] == "forget":
        there = [s for s in there if s["id"] not in args]
    kept.write_text(json.dumps(there))


if __name__ == "__main__":
    main(sys.argv[1:])
