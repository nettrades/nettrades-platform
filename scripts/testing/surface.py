#!/usr/bin/env python3
"""List the parts of the platform, so that none is added without a test.

    python3 scripts/testing/surface.py            what exists, by kind
    python3 scripts/testing/surface.py --check    compare with surface.yml

The parts are read from the files that define them: the Compose services, the
routes of the proxy, the groups of the Coordinator's API and the installer's
profiles. tests/acceptance/surface.yml says for each part which scenarios of
the acceptance tests cover it, or why none does yet.

FOR AI AGENTS: when --check names a part that is new, write a test for it in
tests/acceptance/, give the test a scenario, and add the part to surface.yml.
"untested: <reason>" is allowed, and max_untested in surface.yml counts those.
That number may go down, never up: to add an untested part, cover another one.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
LISTED = REPO / "tests" / "acceptance" / "surface.yml"


def parts(repo: Path = REPO) -> dict:
    compose = yaml.safe_load(
        (repo / "deploy/docker/docker-compose.yaml").read_text(encoding="utf-8")
    )["services"]
    # {{ env "DOMAIN" }} is Traefik's, and stands inside quotes: YAML all the same.
    routes = yaml.safe_load(
        (repo / "deploy/docker/traefik/routes.yml").read_text(encoding="utf-8")
    )
    api = json.loads((repo / "docs/developer/openapi.json").read_text(encoding="utf-8"))
    setup = (repo / "scripts/nettrades-setup.sh").read_text(encoding="utf-8")
    profiles = setup[setup.index("PROFILES (CLI)") : setup.index("OPTIONS (CLI)")]
    return {
        "services": set(compose),
        "routes": set(routes["http"]["routers"]),
        "api": {"/" + path.split("/")[1] for path in api["paths"]},
        "profiles": set(re.findall(r"^ {4}([a-z0-9-]+) +: ", profiles, re.MULTILINE)),
    }


def scenarios(repo: Path = REPO) -> set:
    """The names in @pytest.mark.scenario("...") in the acceptance tests."""
    return {
        node.args[0].value
        for path in (repo / "tests/acceptance").glob("test_*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "scenario"
    }


def problems(existing: dict, known: set, listed: dict) -> list:
    out, untested, used = [], 0, set(listed.get("general") or [])
    for kind, names in existing.items():
        entries = listed.get(kind) or {}
        for name in sorted(names - set(entries)):
            out.append(f"{kind}: '{name}' is new: add a test and list it")
        for name in sorted(set(entries) - names):
            out.append(f"{kind}: '{name}' doesn't exist any more: remove it")
        for name, covered in entries.items():
            if isinstance(covered, str) and re.match(r"untested: \S+", covered):
                untested += 1
            elif isinstance(covered, list) and covered:
                used |= set(covered)
            else:
                out.append(f"{kind}: '{name}': give scenarios, or 'untested: reason'")
    for scenario in sorted(used - known):
        out.append(f"no test has the scenario '{scenario}'")
    for scenario in sorted(known - used):
        out.append(f"the scenario '{scenario}' is listed nowhere")
    limit = listed.get("max_untested", 0)
    if untested > limit:
        out.append(f"{untested} parts are untested, and max_untested is {limit}")
    elif untested < limit:
        out.append(f"only {untested} parts are untested now: lower max_untested to it")
    return out


def main() -> int:
    existing = parts()
    if "--check" not in sys.argv[1:]:
        for kind, names in existing.items():
            print(f"{kind}: {', '.join(sorted(names))}")
        return 0
    listed = yaml.safe_load(LISTED.read_text(encoding="utf-8"))
    found = problems(existing, scenarios(), listed)
    for line in found:
        print(f"ERROR surface.yml: {line}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
