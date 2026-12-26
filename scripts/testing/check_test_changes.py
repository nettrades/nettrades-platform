#!/usr/bin/env python3
"""Find tests that a change removes, skips or empties.

    python3 scripts/testing/check_test_changes.py origin/main

A green run doesn't say whether the code was repaired or the test was. This
compares the tests of two commits and names every test that is gone, that is
skipped now, that asserts less or that runs with fewer cases than before, and every check in a workflow
that no longer counts. Each needs a line in accepted-test-changes.yml with the
reason, so that a person sees it in the review. A renamed test with the same
content, or one moved to another file, is not reported.

FOR AI AGENTS: AGENTS.md, "Green by weakening is not green". If this names a
test you changed to make a check pass, put the test back and repair the code.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
ACCEPTED = Path(__file__).with_name("accepted-test-changes.yml")
SKIPS = {"skip", "skipif", "xfail", "importorskip"}
OTHER = {
    # a pattern that only a test or a check that doesn't count contains
    r"_test\.go$": r"\bt\.Skip(?:f|Now)?\(",
    r"\.test\.js$": r"\b(?:test|it|describe)\.(?:skip|todo|only)\(|\bskip: ?true",
    r"^\.github/workflows/.*\.ya?ml$": r"continue-on-error: ?true|^\s*(?:- )?if: ?(?:false|\$\{\{ ?false)",
}


def cases(test: ast.AST) -> int:
    """How many cases the lists of its pytest.mark.parametrize name."""
    return sum(
        len(value.elts)
        for mark in test.decorator_list
        if isinstance(mark, ast.Call)
        and isinstance(mark.func, ast.Attribute)
        and mark.func.attr == "parametrize"
        for value in mark.args[1:2]
        if isinstance(value, (ast.List, ast.Tuple))
    )


def python_tests(source: str) -> dict:
    """{test name: (assertions, skips, body, cases)}"""
    found = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test"):
            continue
        asserts = skips = 0
        for part in ast.walk(node):
            if isinstance(part, ast.Assert):
                asserts += 1
            elif isinstance(part, ast.Attribute):
                asserts += part.attr in ("raises", "fail")
                skips += part.attr in SKIPS
        body = "\n".join(ast.dump(statement) for statement in node.body)
        found[node.name] = (asserts, skips, body, cases(node))
    return found


def compare_python(before: dict, after: dict) -> list:
    """before and after: {file: {test: (assertions, skips, body, cases)}}"""
    now = {}
    for tests in after.values():
        for name, test in tests.items():
            now.setdefault(name, []).append(test)
    bodies = {t[2] for tests in after.values() for t in tests.values()}
    out = []
    for path, tests in before.items():
        for name, (asserts, skips, body, count) in tests.items():
            same = after.get(path, {}).get(name)
            candidates = [same] if same else now.get(name, [])
            if not candidates:
                if body not in bodies:
                    out.append((f"{path}::{name}", "removed"))
                continue
            best = max(candidates, key=lambda t: t[0])
            if best[1] > skips:
                out.append((f"{path}::{name}", "skipped in more cases"))
            if best[3] < count:
                out.append(
                    (f"{path}::{name}", f"fewer cases: {count} before, {best[3]} now")
                )
            if best[0] < asserts:
                out.append(
                    (
                        f"{path}::{name}",
                        f"asserts less: {asserts} before, {best[0]} now",
                    )
                )
    return out


def _git(*args) -> str:
    """What git prints. Pictures and other files that are not text are read too."""
    return subprocess.run(
        ["git", *args],
        cwd=REPO,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    base = _git("merge-base", sys.argv[1], "HEAD").strip()
    before, after, found = {}, {}, []
    # -z gives each name as it is; without it git puts some between quotes
    names = _git("diff", "--name-status", "--no-renames", "-z", base).split("\0")
    for kind, path in zip(names[::2], names[1::2]):
        old = "" if kind == "A" else _git("show", f"{base}:{path}")
        new = (
            ""
            if kind == "D"
            else (REPO / path).read_text(encoding="utf-8", errors="replace")
        )
        if re.search(r"(^|/)test_[^/]*\.py$", path):
            before[path], after[path] = python_tests(old), python_tests(new)
        for name, pattern in OTHER.items():
            if re.search(name, path):
                was = len(re.findall(pattern, old, re.MULTILINE))
                now = len(re.findall(pattern, new, re.MULTILINE))
                if now > was:
                    found.append((path, "skips a test or ignores a failed check"))
                if kind == "D":
                    found.append((path, "removed"))
    found = compare_python(before, after) + found
    listed = yaml.safe_load(ACCEPTED.read_text(encoding="utf-8")) or {}
    accepted = {e["test"] for e in listed.get("accepted") or [] if e.get("reason")}
    bad = [(test, what) for test, what in found if test not in accepted]
    for test, what in bad:
        print(f"ERROR {test}: {what}")
    if bad:
        print(f"Restore them, or give the reason in {ACCEPTED.relative_to(REPO)}.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
