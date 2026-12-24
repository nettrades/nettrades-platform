"""Every action a workflow uses is pinned to a full commit SHA (#194).

A tag such as "@v4" can be moved by whoever controls the action's
repository, and the next run would execute the new code with this
repository's tokens and secrets. A commit SHA cannot be moved. The version
the SHA stands for is kept in a comment after it, which Dependabot updates
together with the SHA. Local actions ("./...") and Docker images
("docker://...") are not GitHub actions and are left alone.
"""

import re

from conftest import REPO

WORKFLOWS = REPO / ".github" / "workflows"
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(\S+)(.*)$")
PINNED = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
VERSION = re.compile(r"^\s*#\s*v?\d+(\.\d+)*")


def _uses():
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            m = USES.match(line)
            if m and not m.group(1).startswith(("./", "docker://")):
                yield f"{path.name}:{n}", m.group(1), m.group(2)


def test_there_are_actions_to_check():
    assert len(list(_uses())) > 20


def test_every_action_is_pinned_to_a_commit_sha_with_its_version():
    wrong = [
        f"{where}: {ref}{rest}"
        for where, ref, rest in _uses()
        if not PINNED.match(ref) or not VERSION.match(rest)
    ]
    assert (
        not wrong
    ), "pin these by full commit SHA, version in a comment:\n" + "\n".join(wrong)
