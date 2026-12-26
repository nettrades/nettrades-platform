"""The documents must not call an accepted ADR "proposed".

DECISIONS.md is the record of every architecture decision, and each ADR has
a **Status:** line. Other pages refer to ADRs by number, and while an ADR
waited for the maintainer they wrote "ADR-045 (proposed)", "the proposed
ADR-047" and so on. Once the ADR is accepted those words are wrong, and
anyone who reads the page, a person or an agent, takes a settled decision
for an open one (or the reverse: builds against a decision that is still
open).

This test reads the statuses from DECISIONS.md itself, so it needs no
update when an ADR is accepted: the next run lists every page that still
calls it proposed.

Pages that are dated records of what was true on a past day (a review, for
example) keep the words of that day; they are listed in DATED_RECORDS with
the reason.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

# Folders that hold no project prose, or hold copies of it.
SKIP_DIRS = {".git", "node_modules", "site", ".venv", ".venv-docs", "dist", "build"}

# Dated records: they describe the decisions as they stood on their date,
# and say so at the top, so "proposed" there is history, not a mistake.
DATED_RECORDS = {
    # "Date: 2026-12-17": the review that led to ADR-043 to ADR-048 being
    # accepted on 2026-12-18. Its scope line names them as proposed then.
    "docs/developer/architecture-review-2026-12.md",
}

ADR_HEADING = re.compile(r"^## ADR-(\d{3})\b", re.M)
STATUS = re.compile(r"\*\*Status:\*\*\s*\*\*([^*]+)\*\*")

# "proposed ADR-045", "proposed by ADR-045", "proposed as ADR-045",
# "proposed (ADR-045)", "ADR-045 (proposed", "ADR-045, proposed",
# "ADR-045 decision 8, proposed". "A proposed change to ADR-034" is none of
# them: an accepted ADR can have an open change.
PROPOSED = re.compile(
    r"proposed\s+(?:(?:by|as|in)\s+)?ADR-(\d{3})\b"
    r"|proposed\s*\(\s*ADR-(\d{3})\b"
    r"|ADR-(\d{3})(?:\s+decisions?\s+[\d,\s-]+?)?\s*[,(]\s*proposed\b",
    re.I,
)
# A list or table under the words "Proposed decisions", up to the next heading
# or line across the page, and the ADRs its rows are about.
PROPOSED_LIST = re.compile(
    r"\bproposed decisions\b.*?(?=^#|^---|\Z)", re.I | re.M | re.S
)
ROW = re.compile(r"^\s*[|*-]\s*(?:\*\*)?ADR-(\d{3})\b", re.M)


def adr_statuses() -> dict:
    """ADR number -> the first word of its status in DECISIONS.md."""
    text = (REPO / "DECISIONS.md").read_text(encoding="utf-8")
    heads = list(ADR_HEADING.finditer(text))
    out = {}
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        m = STATUS.search(text, h.end(), end)
        if m:
            out[h.group(1)] = m.group(1).split()[0]
    return out


def _pages():
    for p in sorted(REPO.rglob("*.md")):
        rel = p.relative_to(REPO)
        if SKIP_DIRS.intersection(rel.parts) or rel.as_posix() == "DECISIONS.md":
            continue
        yield rel.as_posix(), p


def stale_mentions(statuses: dict, pages) -> list:
    """Every 'proposed' mention of an ADR whose status is Accepted."""
    found = []
    for rel, path in pages:
        if rel in DATED_RECORDS:
            continue
        # The whole page at once: a mention can be split across two lines
        # ("(ADR-048,\n  proposed)"), and every \s in the pattern matches a
        # line break too.
        text = path.read_text(encoding="utf-8", errors="replace")
        mentions = [
            (m.start(), next(g for g in m.groups() if g))
            for m in PROPOSED.finditer(text)
        ]
        for part in PROPOSED_LIST.finditer(text):
            mentions += [
                (part.start() + row.start(1), row.group(1))
                for row in ROW.finditer(part.group(0))
            ]
        for position, adr in sorted(set(mentions)):
            if statuses.get(adr) == "Accepted":
                n = text.count("\n", 0, position) + 1
                found.append(f"{rel}:{n}: ADR-{adr} is Accepted in DECISIONS.md")
    return found


def test_statuses_are_read_from_decisions():
    statuses = adr_statuses()
    # A broken parser would make the main test pass by finding nothing.
    assert len(statuses) >= 45, statuses
    assert statuses["047"] == "Accepted"
    assert statuses["005"] == "Superseded"


def test_the_pattern_finds_each_form(tmp_path):
    page = tmp_path / "p.md"
    page.write_text(
        "the proposed ADR-047 moves it\n"
        "Providers (ADR-045, proposed): a registry\n"
        "| x | ADR-044 (proposed), #178 |\n"
        "the broker (ADR-045 decision 8, proposed).\n"
        "Agent Studio (ADR-042, proposed) waits\n"
        "ADR-047 (accepted) moved it\n"
        "the model cache (ADR-048,\n  proposed).\n"
        "Proposed (ADR-048): on shared computers\n"
        "Proposed by ADR-047: enrolment\n"
        "both are proposed as ADR-045 decisions 10 and 11\n"
        "a proposed change to ADR-044\n"
        "- **Proposed decisions** (waiting for the maintainer):\n"
        "\n"
        "| ADR | What it changes |\n"
        "|---|---|\n"
        "| ADR-042 Agent Studio | a tab |\n"
        "| ADR-047 One daemon | replaces ADR-044 here |\n"
        "\n"
        "## Accepted\n"
        "| ADR-048 | enrolment |\n",
        encoding="utf-8",
    )
    found = stale_mentions(
        {
            "042": "Proposed",
            "044": "Accepted",
            "045": "Accepted",
            "047": "Accepted",
            "048": "Accepted",
        },
        [("p.md", page)],
    )
    lines = [f.split(":")[1] for f in found]
    assert lines == ["1", "2", "3", "4", "7", "9", "10", "11", "18"], found


def test_no_page_calls_an_accepted_adr_proposed():
    found = stale_mentions(adr_statuses(), _pages())
    assert not found, "Pages still call an accepted ADR proposed:\n" + "\n".join(found)


def test_dated_records_exist():
    # An exemption for a page that is gone would hide nothing but would
    # outlive its reason.
    for rel in DATED_RECORDS:
        assert (REPO / rel).is_file(), rel
