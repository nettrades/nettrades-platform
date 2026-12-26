"""What README-AGENT.md and AGENTS.md name is really there.

An agent follows its instructions also when the code has moved on, so a path
that no longer exists sends it the wrong way. README-AGENT.md stays short for
the same reason: what nobody reads, nobody corrects.
"""

import re

import pytest

from conftest import REPO

LONGEST = 150
# A path in `backticks` has a / in it. A file name alone can be an example.
PATH = re.compile(r"`(\.?[\w*-][\w.*-]*/(?:[\w.*-]+/)*[\w.*-]*)`")
LINK = re.compile(r"\]\((?!https?://|#|mailto:)([^)#\s]+)")


def named(text):
    """The paths that a page names, in links and in backticks."""
    return set(PATH.findall(text)) | set(LINK.findall(text))


def missing(text):
    return sorted(p for p in named(text) if not any(REPO.glob(p.rstrip("/"))))


def test_it_finds_what_is_not_there():
    text = "`scripts/` `src/core/app.py` `scripts/phase-*.sh` [a](README.md#top)"
    assert missing(text) == []
    assert missing(text + " `scripts/no.sh` `no/such/` [b](docs/no.md)") == [
        "docs/no.md",
        "no/such/",
        "scripts/no.sh",
    ]


@pytest.mark.parametrize("page", ["README-AGENT.md", "AGENTS.md"])
def test_every_path_exists(page):
    assert missing((REPO / page).read_text(encoding="utf-8")) == []


def test_the_guide_stays_short():
    lines = (REPO / "README-AGENT.md").read_text(encoding="utf-8").splitlines()
    assert len(lines) <= LONGEST
