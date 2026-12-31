#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/release/staging.py
# PURPOSE:
#   Staged rollout of NODE and Coordinator updates (ADR-041). A new version reaches a share
#   of installations first, then everyone, so a bad release can be stopped
#   before it reaches millions of machines.
#
#   electron-updater reads `stagingPercentage` from the update feeds
#   (latest.yml, latest-mac.yml, latest-linux.yml, latest-linux-arm64.yml)
#   of the newest published GitHub release:
#     missing  everyone updates
#     0        nobody new updates (paused). Installs that already
#              downloaded the update still install it.
#     N        installs whose stable random id falls under N% update.
#              The id never changes, so raising N keeps earlier installs in.
#
#   This script edits only that one top-level line, so every checksum in
#   the feed stays valid.
#
#   A Coordinator's updater reads coordinator-stable.json instead
#   (coordinator_release.py): the newest release of each major version, each
#   with a `percent` of the same meaning. --version says whose share is
#   meant; those of the other major versions stay as they are.
# Standard library only: it runs on any runner.
#
# USAGE:
#   staging.py get FEED
#   staging.py set PERCENT FEED...                    # 0..100; 100 = everyone
#   staging.py advance --published-at ISO8601 FEED... # the automatic schedule
#   Each needs --version X.Y.Z when a FEED is a coordinator-*.json.
#
# SCHEDULE (advance): 10% when published (release.yml), 50% after 2 days,
#   everyone after 5 days. A paused release (0) is never advanced, and a
#   percentage is never lowered.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

KEY = "stagingPercentage"
KEY_LINE = re.compile(rf"^{KEY}:.*\n?", re.MULTILINE)
VALUE = re.compile(rf"^{KEY}:\s*['\"]?(\d+)['\"]?\s*$", re.MULTILINE)
SCHEDULE = [(timedelta(days=5), 100), (timedelta(days=2), 50)]


def parse_percentage(text: str) -> int:
    """A percentage typed by a person: an integer 0..100, nothing else."""
    s = str(text).strip()
    if not re.fullmatch(r"\d{1,3}", s) or int(s) > 100:
        raise ValueError(
            f"percentage must be a whole number from 0 to 100, not {text!r}"
        )
    return int(s)


def _check_feed(text: str) -> None:
    if not (
        re.search(r"^version:\s*\S", text, re.MULTILINE)
        and re.search(r"^(path|files):", text, re.MULTILINE)
    ):
        raise ValueError(
            "not an electron-updater update feed (no top-level version and path/files)"
        )


def get_staging(text: str) -> int:
    """The feed's percentage; 100 when the key is absent (everyone)."""
    _check_feed(text)
    m = VALUE.search(text)
    return int(m.group(1)) if m else 100


def set_staging(text: str, percentage: int) -> str:
    """Return the feed with `stagingPercentage` set; 100 removes the key."""
    if (
        isinstance(percentage, bool)
        or not isinstance(percentage, int)
        or not 0 <= percentage <= 100
    ):
        raise ValueError(f"percentage must be an int from 0 to 100, not {percentage!r}")
    _check_feed(text)
    out = KEY_LINE.sub("", text)
    if percentage == 100:
        return out
    if out and not out.endswith("\n"):
        out += "\n"
    return out + f"{KEY}: {percentage}\n"


def _offer(text: str, version: str | None) -> tuple[dict, dict]:
    """The list in a coordinator-*.json, and the release in it that is meant."""
    if not version:
        raise ValueError("a Coordinator's list of releases needs --version")
    listed = json.loads(text)
    try:
        offer = next(o for o in listed["releases"] if o["version"] == version)
        parse_percentage(offer["percent"])
    except (KeyError, TypeError):
        raise ValueError("not a Coordinator's list of releases") from None
    except StopIteration:
        raise ValueError(f"the list of releases doesn't name {version}") from None
    return listed, offer


def share(feed: Path, text: str, version: str | None) -> int:
    """The percentage in a feed of either kind."""
    if feed.suffix == ".json":
        return int(_offer(text, version)[1]["percent"])
    return get_staging(text)


def with_share(feed: Path, text: str, version: str | None, percentage: int) -> str:
    """The feed of either kind with another percentage."""
    if feed.suffix != ".json":
        return set_staging(text, percentage)
    listed, offer = _offer(text, version)
    offer["percent"] = percentage
    return json.dumps(listed) + "\n"


def next_percentage(current: int, published_at: datetime, now: datetime) -> int:
    """The automatic schedule. Paused (0) and full (100) are left alone."""
    if current <= 0 or current >= 100:
        return current
    age = now - published_at
    for after, pct in SCHEDULE:
        if age >= after:
            return max(current, pct)
    return current


def _iso(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("get")
    g.add_argument("feed", type=Path)
    s = sub.add_parser("set")
    s.add_argument("percentage")
    s.add_argument("feeds", type=Path, nargs="+")
    a = sub.add_parser("advance")
    a.add_argument("--published-at", required=True)
    a.add_argument("feeds", type=Path, nargs="+")
    for command in (g, s, a):
        command.add_argument("--version", help="for a coordinator-*.json")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "get":
            print(share(args.feed, args.feed.read_text(), args.version))
            return 0
        if args.cmd == "set":
            pct = parse_percentage(args.percentage)
        else:
            published, now = _iso(args.published_at), datetime.now(timezone.utc)
        # Read and validate every feed first, then write: one bad file must
        # not leave the others half-updated.
        plan = []
        for f in args.feeds:
            text = f.read_text()
            cur = share(f, text, args.version)
            new = pct if args.cmd == "set" else next_percentage(cur, published, now)
            changed = with_share(f, text, args.version, new) if new != cur else None
            plan.append((f, cur, new, changed))
        for f, cur, new, updated in plan:
            if updated is not None:
                f.write_text(updated)
            print(
                f"{f.name}: {cur}% -> {new}%"
                if new != cur
                else f"{f.name}: {cur}% (unchanged)"
            )
    except (OSError, ValueError) as e:
        print(f"staging.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
