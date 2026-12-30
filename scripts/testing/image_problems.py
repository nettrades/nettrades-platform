#!/usr/bin/env python3
"""Say whether an image has parts with a known problem that is repaired already.

    python3 scripts/testing/image_problems.py after.json --before before.json
    python3 scripts/testing/image_problems.py now.json --count

The files are results of `trivy image --format json`. The workflow
.github/workflows/image-parts.yml makes them:

- For a pull request there are two: the image as it was and as it is now. Only
  what the change brings in counts. A problem that became known last night in
  a part that nobody touched must not stop somebody else's work; the weekly
  run finds that one.
- On main and every week there is one, and everything in it counts. --count
  prints only how many, because these logs are public. The list goes to the
  repository's security page, which its maintainers can read.

Ends with 0 when nothing counts, 1 when something does, and 2 when a file is
not a result of Trivy, so that a scan that didn't happen never looks green.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


class NoResult(Exception):
    """This file does not say what is in an image."""


def problems(file: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """{(problem, package): (version, repaired in)} of one result."""
    try:
        result = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise NoResult(f"{file} can't be read: {error}") from error
    # An image always has at least the packages of its operating system, so a
    # result without any part is a scan that found nothing to look at.
    if not isinstance(result, dict) or not result.get("Results"):
        raise NoResult(f"{file} names no part of an image")
    return {
        (found["VulnerabilityID"], found["PkgName"]): (
            found["InstalledVersion"],
            found["FixedVersion"],
        )
        for part in result["Results"]
        for found in part.get("Vulnerabilities") or []
        if found.get("FixedVersion")
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("now", type=Path)
    parser.add_argument("--before", type=Path, help="the image without the change")
    parser.add_argument("--count", action="store_true", help="print no names")
    args = parser.parse_args(argv)
    try:
        now = problems(args.now)
        before = problems(args.before) if args.before else {}
    except NoResult as error:
        print(f"No answer: {error}. Look at the step before this one.")
        return 2

    new = {key: versions for key, versions in now.items() if key not in before}
    if not new:
        print("No part with a known serious problem that has a repaired version.")
        return 0
    if args.count:
        print(
            f"{len(new)} known serious problem(s) have a repaired version. The "
            "list is on the repository's security page (Code scanning)."
        )
        return 1
    print("This change brings in parts that have a repaired version:")
    packages = {(name, *versions) for (_, name), versions in new.items()}
    for name, version, repaired in sorted(packages):
        print(f"  {name} {version}: take {repaired}")
    print(
        "Take the repaired version, or a newer base image. When there is none "
        "yet, wait with this change."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
