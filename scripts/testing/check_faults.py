#!/usr/bin/env python3
"""Break a promise of the platform on purpose, and see whether the tests notice.

    python3 scripts/testing/check_faults.py              all of them
    python3 scripts/testing/check_faults.py ID [ID ...]  only these
    python3 scripts/testing/check_faults.py --list

faults.yml lists what must stay true. Each entry has a small change that breaks
the promise, and the tests that must fail then. The change is made in a copy of
the repository, never in this checkout. When no test fails, a test was weakened
or lost.

FOR AI AGENTS
- Repaired a mistake? Add an entry with the test that watches over it, so that
  a later change can't bring the mistake back unnoticed. Write what must stay
  true, not what was wrong: this file is public.
- "stale" means that the code changed and the text to replace is no longer
  there. Describe the same break in the new code. Remove an entry only when
  the promise itself has ended, and say why in the commit.
- "not noticed" means that a test needs repair, not that the entry is wrong.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
CATALOGUE = Path(__file__).with_name("faults.yml")


def load() -> list:
    return yaml.safe_load(CATALOGUE.read_text(encoding="utf-8"))["faults"]


def broken_text(fault: dict, text: str) -> str | None:
    """The file with the fault in it, or None when the fault is stale."""
    if text.count(fault["find"]) != 1:
        return None
    return text.replace(fault["find"], fault["replace"])


def copy_repository(to: Path) -> None:
    """The tracked files as they are now, and as a git repository, because
    some tests ask git for file modes."""
    names = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True
    ).stdout.decode()
    for name in filter(None, names.split("\0")):
        source = REPO / name
        if source.is_file():
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, to / name)
    for command in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *command], cwd=to, check=True, capture_output=True)


def run_tests(root: Path, tests: list) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests],
        cwd=root / "src" / "core",
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout[-1500:]


def main() -> int:
    faults, wanted = load(), sys.argv[1:]
    if wanted == ["--list"]:
        for f in faults:
            print(f"{f['id']}: {f['promise']}")
        return 0
    if unknown := set(wanted) - {f["id"] for f in faults}:
        print(f"ERROR no such fault: {', '.join(sorted(unknown))}")
        return 2
    faults = [f for f in faults if not wanted or f["id"] in wanted]
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        copy.mkdir()
        copy_repository(copy)
        tests = sorted({t for f in faults for t in f["tests"]})
        code, output = run_tests(copy, tests)
        if code != 0:
            print(output)
            print("ERROR the tests must pass before a fault is put in")
            return 2
        for fault in faults:
            path = copy / fault["file"]
            text = path.read_text(encoding="utf-8")
            broken = broken_text(fault, text)
            if broken is None:
                print(f"ERROR {fault['id']}: stale, the text isn't in {fault['file']}")
                failed += 1
                continue
            path.write_text(broken, encoding="utf-8")
            code, output = run_tests(copy, fault["tests"])
            path.write_text(text, encoding="utf-8")
            # 1: a test failed. Other codes: pytest couldn't run the tests, or
            # found none, which says nothing about them.
            if code == 1:
                print(f"noticed {fault['id']}")
            else:
                why = "not noticed" if code == 0 else f"pytest exited {code}"
                print(f"ERROR {fault['id']}: {why} by {' '.join(fault['tests'])}")
                failed += 1
    print(f"{len(faults) - failed} of {len(faults)} faults noticed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
