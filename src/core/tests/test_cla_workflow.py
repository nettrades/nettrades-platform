"""The CLA bot's comment must render correctly, and the CLA a contributor is
shown must be the one the bot records them as signing.

contributor-assistant/github-action v2.6.1 replaces only `$you` in
custom-notsigned-prcomment (src/pullrequest/pullRequestCommentContent.ts).
Any other $name is printed as is: PR #143's comment began
"👋 @$contributorName".
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]


def cla_step():
    wf = yaml.safe_load((REPO / ".github/workflows/cla.yml").read_text())
    steps = wf["jobs"]["CLAAssistant"]["steps"]
    return next(
        s
        for s in steps
        if str(s.get("uses", "")).startswith("contributor-assistant/github-action")
    )


def test_only_supported_placeholders_in_the_comments():
    w = cla_step()["with"]
    for key in ("custom-notsigned-prcomment", "custom-allsigned-prcomment"):
        placeholders = set(re.findall(r"\$[A-Za-z_]+", w.get(key, "")))
        assert placeholders <= {"$you"}, f"{key}: {placeholders}"


def test_the_linked_cla_is_the_document_being_signed():
    w = cla_step()["with"]
    doc = w["path-to-document"]
    m = re.fullmatch(
        r"https://raw\.githubusercontent\.com/nettrades/nettrades-platform/([^/]+)/(.+)",
        doc,
    )
    assert m, doc
    branch, path = m.groups()
    shown = f"https://github.com/nettrades/nettrades-platform/blob/{branch}/{path}"
    assert shown in w["custom-notsigned-prcomment"]
    assert (REPO / path).exists()
    assert branch == "main", "the CLA is read from main, where changes to it are merged"
