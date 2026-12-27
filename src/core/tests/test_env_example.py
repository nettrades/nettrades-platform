"""Every name in deploy/docker/.env.example is one that a program reads (#634).

The installation copies the file to .env, and an administrator takes what
stands in it for the settings there are. A name counts as read where a program
or docker-compose.yaml takes its value: writing a value into .env, a comment or
a document isn't enough.
"""

import re
import subprocess

import pytest

from conftest import REPO

EXAMPLE = "deploy/docker/.env.example"
# Read by restic, which backup.sh starts with the settings in its environment.
BY_RESTIC = {
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "B2_ACCOUNT_ID",
    "B2_ACCOUNT_KEY",
    "RESTIC_REST_USERNAME",
    "RESTIC_REST_PASSWORD",
}
# An option in a comment ("# NAME=...") is one too.
NAMES = sorted(
    set(
        re.findall(
            r"^(?:# )?([A-Z][A-Z0-9_]+)=",
            (REPO / EXAMPLE).read_text(encoding="utf-8"),
            re.M,
        )
    )
)


def programs():
    """The text of what runs on a Coordinator, without lines of comments."""
    files = subprocess.run(
        ["git", "ls-files", "deploy/docker", "scripts", "src/core"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    text = []
    for name in files:
        if "/tests/" in name or not name.endswith((".py", ".sh", ".yaml")):
            continue
        for line in (REPO / name).read_text(encoding="utf-8").splitlines():
            if not line.lstrip().startswith(("#", "log_", "echo ")):
                text.append(line)
    return "\n".join(text)


@pytest.fixture(scope="module")
def code():
    return programs()


def is_read(name, code):
    return bool(
        re.search(
            # ${NAME...}, $NAME in Compose files and scripts; a name in quotes
            # that Python or env_get asks for; sed on the line of .env.
            rf"\$\{{{name}\b|\$\{{!{name}\b"
            rf"|(?:getenv|environ\.get|env_int|env_get|env_value)\(?\s*[\"']?{name}\b"
            rf"|environ\[[\"']{name}[\"']\]|\^{name}=",
            code,
        )
    )


@pytest.mark.parametrize("name", NAMES)
def test_a_program_reads_it(name, code):
    assert name in BY_RESTIC or is_read(name, code), f"nothing reads {name}"


def test_a_name_that_is_only_written_does_not_count():
    assert not is_read("GONE", 'GONE=$(new)\nsafe_sed "$ENV" "GONE" "$GONE"')
    assert is_read("KEPT", "      - KEPT=${KEPT:-}")


def test_restic_gets_the_settings_of_the_storage():
    """backup.sh exports all of .env before it starts restic."""
    text = (REPO / "scripts/backup.sh").read_text(encoding="utf-8")
    upload = text[text.index("BACKUP_REPOSITORY is not set") - 1500 :]
    assert upload.index("set -a") < upload.index("source") < upload.index("set +a")
    assert upload.index("set +a") < upload.index("restic snapshots")


def test_each_name_stands_once():
    text = (REPO / EXAMPLE).read_text(encoding="utf-8")
    names = re.findall(r"^([A-Z][A-Z0-9_]+)=", text, re.M)
    assert sorted(names) == sorted(set(names))
