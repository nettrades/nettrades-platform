"""scripts/lib holds only what a script uses (#634).

A helper that nothing calls still looks like the way to do a thing, and is
found and copied. So each file there is loaded by something, and each of its
functions is called.
"""

import re
import subprocess

import pytest

from conftest import REPO


def tracked(*patterns):
    out = subprocess.run(
        ["git", "ls-files", "--", *patterns],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [n for n in out.splitlines() if (REPO / n).is_file()]


def words(text):
    """What stands in it outside comments and exports."""
    lines = (
        line
        for line in text.splitlines()
        if not line.lstrip().startswith(("#", "export -f"))
    )
    return re.findall(r"[\w.-]+", "\n".join(lines))


LIBRARY = tracked("scripts/lib/*.sh")
# The programs that load the library. A test alone doesn't keep a helper.
USERS = {
    name: words((REPO / name).read_text(encoding="utf-8"))
    for name in tracked("*.sh", "*.ps1", "launcher/*.js", "deploy/*.yaml", "src/*.py")
    if "/tests/" not in name and "/test/" not in name
}


@pytest.mark.parametrize("name", LIBRARY)
def test_each_file_is_loaded_and_each_function_is_called(name):
    file = name.rsplit("/", 1)[-1]
    assert any(file in used for user, used in USERS.items() if user != name), name

    own = (REPO / name).read_text(encoding="utf-8")
    for function in re.findall(r"^([a-z_0-9]+)\(\)", own, re.M):
        # Once is where it is defined.
        called = USERS[name].count(function) > 1 or any(
            function in used for user, used in USERS.items() if user != name
        )
        assert called, f"nothing calls {function} of {name}"
