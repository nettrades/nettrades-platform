#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
# FILE: scripts/docs/controls.py
# PURPOSE:
#   The tables of docs/governance/security.md, from docs/governance/controls.yml.
#
#       python scripts/docs/controls.py           is the page up to date, and do
#                                                 the named tests exist?
#       python scripts/docs/controls.py --write   writes the tables
#
#   The unit tests do the same check, so a promise can't outlive its test.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
LISTED = REPO / "docs/governance/controls.yml"
PAGE = REPO / "docs/governance/security.md"
BEGIN = "<!-- controls: written by scripts/docs/controls.py --write -->"
END = "<!-- /controls -->"
WEB = "https://github.com/nettrades/nettrades-platform"
# How a test begins in each language; %s is its name.
WRITTEN = {
    ".py": r"^\s*(?:async )?def %s\(",
    ".go": r"^func %s\(",
    ".js": r"^\s*(?:test|it)\((['\"`])%s\1",
}


def problems(listed: dict, repo: Path = REPO) -> list[str]:
    """What is wrong with the list, one line for each."""
    found, seen = [], set()
    for area in listed["areas"]:
        for c in area["controls"]:
            name = c["id"]
            if name in seen:
                found.append(f"{name}: is listed twice")
            seen.add(name)
            if unknown := set(c.get("owasp", [])) - set(listed["risks"]):
                found.append(f"{name}: unknown risk {', '.join(sorted(unknown))}")
            if bool(c.get("tests")) == bool(c.get("issue")):
                found.append(f"{name}: needs tests, or the issue that will build it")
            for test in c.get("tests", []):
                if not _exists(test, repo):
                    found.append(f"{name}: there is no test {test}")
    return found


def _exists(test: str, repo: Path) -> bool:
    file, _, name = test.partition("::")
    pattern = WRITTEN.get(Path(file).suffix)
    path = repo / file
    if not (pattern and name and path.is_file()):
        return False
    text = path.read_text(encoding="utf-8")
    return bool(re.search(pattern % re.escape(name), text, re.MULTILINE))


def _proof(c: dict) -> str:
    if "issue" in c:
        return f"planned: [#{c['issue']}]({WEB}/issues/{c['issue']})"
    files = dict.fromkeys(t.partition("::")[0] for t in c["tests"])
    return ", ".join(f"[{Path(f).name}]({WEB}/blob/main/{f})" for f in files)


def tables(listed: dict) -> str:
    out = []
    for area in listed["areas"]:
        out += [f"### {area['name']}", "", "| What is true | Risks | Tests |"]
        out += ["| --- | --- | --- |"]
        for c in area["controls"]:
            risks = ", ".join(c.get("owasp", [])) or "–"
            out.append(f"| {c['says']} | {risks} | {_proof(c)} |")
        out.append("")
    out += ["### The risks", "", "| | |", "| --- | --- |"]
    out += [f"| {number} | {name} |" for number, name in listed["risks"].items()]
    return "\n".join(out) + "\n"


def with_tables(page: str, listed: dict) -> str:
    before, _, rest = page.partition(BEGIN)
    _, _, after = rest.partition(END)
    return f"{before}{BEGIN}\n\n{tables(listed)}\n{END}{after}"


def main() -> int:
    listed = yaml.safe_load(LISTED.read_text(encoding="utf-8"))
    wrong = problems(listed)
    page = PAGE.read_text(encoding="utf-8")
    new = with_tables(page, listed)
    if not wrong and sys.argv[1:] == ["--write"]:
        PAGE.write_text(new, encoding="utf-8")
    elif new != page:
        wrong.append("security.md: run python scripts/docs/controls.py --write")
    print("\n".join(wrong) or "The controls and their tests are up to date.")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
