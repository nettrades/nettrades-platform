"""The documents say what the code says.

People and AI agents start from the documents. When a page names a file that
is gone, a wrong version or an old branch, they build on something that isn't
there. These tests compare a few facts that went wrong before with the place
in the repository that decides them:

- the PostgreSQL version: the image in docker-compose.yaml;
- the branch to clone: main;
- the files and folders a page names: the repository itself;
- the modules in COMPONENT-MAP.md: the folder that its heading names;
- pages that draw an earlier design say so.

To correct a failure, change the page. The lists of exceptions below are for
pages that are right as they are, each with its reason. An exception whose
reason is gone fails too.

Not checked: docs/archive/ and the reviews, which record a past day;
DECISIONS.md and the rules for agents in .github/, which only the maintainer
changes; third-party/ and LEGAL/.
"""

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
COMPOSE = REPO / "deploy" / "docker" / "docker-compose.yaml"

RECORDS = ("docs/archive/", "docs/developer/reviews/", "third-party/", "LEGAL/")
# These pages describe what was true on the days they name.
DATED = {
    "docs/developer/architecture-review-2026-12.md",
    "docs/governance/changelog.md",
}
# Only the maintainer changes these.
GOVERNANCE = re.compile(r"^(?:DECISIONS|\.github/AGENT-[A-Z-]+)\.md$")


def _tracked() -> list:
    """Every file in git, without the quotes that git puts around rare letters."""
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [f for f in out.split("\0") if f]


FILES = _tracked()
FOLDERS = {p.as_posix() for f in FILES for p in Path(f).parents}
PAGES = [
    f
    for f in FILES
    if f.endswith(".md")
    and not f.startswith(RECORDS)
    and f not in DATED
    and not GOVERNANCE.match(f)
    and (REPO / f).is_file()
]


def text_of(page: str) -> str:
    return (REPO / page).read_text(encoding="utf-8", errors="replace")


def line_of(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


def test_there_are_pages_to_check():
    # A broken list would let every test below pass by finding nothing.
    assert len(PAGES) > 80
    assert {"README.md", "VERIFICATION.md", "docs/developer/overview.md"} <= set(PAGES)
    # An exception for a page that is gone would outlive its reason.
    assert DATED <= set(FILES)


# --- PostgreSQL -------------------------------------------------------------

# "PostgreSQL 16", "PostgreSQL + pgvector | 16", "postgres:16", "pgvector:pg16",
# "pgvector:1.0.0-pg16"
POSTGRES = re.compile(
    r"\b(?:postgres(?:ql)?(?:\s*\+\s*pgvector)?[*`\s|]{1,6}|postgres:|pgvector:(?:[\d.]+-)?pg)(1\d)\b",
    re.I,
)


def postgres_versions(text: str) -> list:
    return [(line_of(text, m.start()), m.group(1)) for m in POSTGRES.finditer(text)]


def test_the_pattern_finds_each_way_to_write_the_version():
    text = (
        "PostgreSQL 17 + pgvector\n"
        "| **PostgreSQL + pgvector** | 17 |\n"
        "| PostgreSQL + pgvector | 17 |\n"
        "`pgvector/pgvector:pg17`\n"
        "Container: postgres:17<br>\n"
        "PostgreSQL 15.4 with pgvector\n"
        "`pgvector/pgvector:1.0.0-pg17@sha256:0123`\n"
    )
    assert [n for n, _ in postgres_versions(text)] == [1, 2, 3, 4, 5, 6, 7]


def test_every_page_names_the_postgres_version_that_runs():
    runs = re.search(
        r"image:\s*pgvector/pgvector:(?:[\d.]+-)?pg(\d+)", COMPOSE.read_text("utf-8")
    )
    assert runs, "docker-compose.yaml no longer names a pgvector image"
    wrong = [
        f"{page}:{line}: PostgreSQL {version}, but {runs.group(1)} runs"
        for page in PAGES
        for line, version in postgres_versions(text_of(page))
        if version != runs.group(1)
    ]
    assert not wrong, "\n".join(wrong)


# --- The branch to clone ----------------------------------------------------

CLONE = re.compile(r"git clone[^\n]*?\s(?:-b|--branch)[ =](\S+)")


def test_new_installations_start_from_main():
    wrong = []
    for page in PAGES:
        text = text_of(page)
        wrong += [
            f"{page}:{line_of(text, m.start())}: clones {m.group(1)}"
            for m in CLONE.finditer(text)
            if m.group(1) != "main"
        ]
        wrong += [
            f"{page}:{line_of(text, m.start())}: sends people to {m.group(0)}"
            for m in re.finditer(r"\bdev-deployment\d*\b", text)
        ]
    assert not wrong, "\n".join(wrong)


def test_the_setup_is_not_started_with_sudo():
    # It asks for the password itself where it needs it. Started with sudo,
    # everything it makes belongs to root, and the next run as a normal user
    # can't change it.
    wrong = [
        f"{page}:{line_of(text_of(page), m.start())}"
        for page in PAGES
        for m in re.finditer(r"sudo (?:bash )?\S*nettrades-setup\.sh", text_of(page))
    ]
    assert not wrong, "started with sudo:\n" + "\n".join(wrong)


# --- Files and folders ------------------------------------------------------

TOP = (
    "scripts/ docs/ src/ deploy/ launcher/ odoo-modules/ nettrades-node/ requirements/"
).split()
PATH = re.compile(r"(?<![\w/.~$}-])((?:%s)[\w./-]+)" % "|".join(TOP))
CODE = re.compile(r"`([^`\n]+)`")
# A page may name a file that isn't there if it says so in the same place.
SAYS_SO = re.compile(
    r"\b(?:planned|deleted|removed|retired|(?:doesn't|don't|does not|do not) exist)\b",
    re.I,
)


def paragraph(text: str, position: int) -> str:
    """The table row or the paragraph around a position."""
    start = text.rfind("\n", 0, position) + 1
    end = text.find("\n", position)
    line = text[start : end if end >= 0 else len(text)]
    if line.lstrip().startswith("|"):
        return line
    start = text.rfind("\n\n", 0, position)
    end = text.find("\n\n", position)
    return text[max(start, 0) : end if end >= 0 else len(text)]


def missing_paths(text: str, exists) -> list:
    """(line, path) for each path in code marks that isn't in the repository."""
    found = []
    for code in CODE.finditer(text):
        for m in PATH.finditer(code.group(1)):
            path = m.group(1).rstrip(".")
            after = code.group(1)[m.end(1) : m.end(1) + 1]
            if after in ("*", "<", "{", "$") or path.endswith("-"):
                continue  # the start of a name that isn't written out
            if exists(path.rstrip("/")):
                continue
            if SAYS_SO.search(paragraph(text, code.start())):
                continue
            found.append((line_of(text, code.start()), path))
    return found


def in_repository(path: str) -> bool:
    return path in FILES or path in FOLDERS


def made_by_the_installation(paths: list) -> set:
    """Of these paths, the ones .gitignore covers: they come later."""
    if not paths:
        return set()
    ask = "\0".join(p for q in paths for p in (q, q.rstrip("/") + "/x"))
    out = subprocess.run(
        ["git", "-C", str(REPO), "check-ignore", "-z", "--stdin", "--no-index"],
        input=ask,
        capture_output=True,
        text=True,
    )
    assert out.returncode in (0, 1), out.stderr
    ignored = set(out.stdout.split("\0"))
    return {p for p in paths if p in ignored or p.rstrip("/") + "/x" in ignored}


def test_missing_paths_are_found():
    text = (
        "Run `scripts/gone.sh --all` first.\n\n"
        "`scripts/here.sh` is fine, and so is `src/core/`.\n\n"
        "| `src/old.py` | removed in #1 |\n"
        "| `src/other.py` | the router |\n\n"
        "The files\n`docs/a.md` and `docs/b.md`\nare deleted.\n\n"
        "`scripts/phase-*.sh`, `~/scripts/mine.sh`, `deploy/docker/<name>.yaml`\n"
    )
    here = {"scripts/here.sh", "src/core"}
    assert missing_paths(text, here.__contains__) == [
        (1, "scripts/gone.sh"),
        (6, "src/other.py"),
    ]


def test_pages_name_only_files_that_exist():
    found = [
        (page, line, path)
        for page in PAGES
        for line, path in missing_paths(text_of(page), in_repository)
    ]
    later = made_by_the_installation([path for _, _, path in found])
    wrong = [f"{p}:{n}: {path}" for p, n, path in found if path not in later]
    assert not wrong, "not in the repository:\n" + "\n".join(wrong)


# The pages a newcomer opens first. They must not send anyone to a page that
# is gone, also when they name it without its folder.
START = [
    "README.md",
    "README-AGENT.md",
    "HANDOFF.md",
    "VERIFICATION.md",
    "COMPONENT-MAP.md",
    "docs/index.md",
    "docs/developer/index.md",
    "docs/developer/overview.md",
    "docs/developer/HANDOFF.md",
    "docs/developer/architecture.md",
    "docs/developer/getting-started.md",
    "docs/developer/WORKFLOW.md",
]


@pytest.mark.parametrize("page", START)
def test_a_starting_page_names_only_documents_that_exist(page):
    names = {Path(f).name for f in FILES}
    text = text_of(page)
    wrong = []
    for m in CODE.finditer(text):
        for word in re.findall(r"[\w./-]+\.md\b", m.group(1)):
            if Path(word).name not in names:
                wrong.append(f"{page}:{line_of(text, m.start())}: {word}")
    assert not wrong, "\n".join(wrong)


MAP_HEADING = re.compile(r"^## \d+\. `([\w./-]+/)` — Map$", re.M)


def test_the_component_map_names_only_modules_that_exist():
    text = text_of("COMPONENT-MAP.md")
    headings = list(MAP_HEADING.finditer(text))
    assert len(headings) >= 2, "no section with a folder in its heading"
    wrong = []
    for h in headings:
        end = text.find("\n## ", h.end())
        section = text[h.end() : end if end >= 0 else len(text)]
        for row in re.findall(r"^\| (`[^|]+) \|", section, re.M):
            for name in CODE.findall(row):
                if not re.search(r"\.\w+$", name) or "*" in name:
                    continue  # a folder or a pattern
                if not (in_repository(h.group(1) + name) or in_repository(name)):
                    wrong.append(h.group(1) + name)
    assert not wrong, "COMPONENT-MAP.md names files that don't exist: " + ", ".join(
        wrong
    )


# --- The installation --------------------------------------------------------

SETUP = REPO / "scripts" / "nettrades-setup.sh"
# In --help, but not in the README's table: they are explained elsewhere or do
# nothing that a person has to know.
NOT_IN_README = {
    "--help": "is in the README's section Usage",
    "--inference-capability": "is explained in gpu-worker.md",
}
# Read by the script, but not in its --help.
NOT_IN_HELP = {
    "--help": "is what prints it",
    "--per-user": "is for scripts/per-user-setup.sh",
    "--token": "is refused, with a word about --token-file",
}


def test_the_readme_has_every_option_of_the_setup():
    options = SETUP.read_text("utf-8").split("OPTIONS (CLI):")[1].split("EXAMPLES:")[0]
    offered = set(re.findall(r"^    (--[a-z-]+)", options, re.M))
    table = text_of("README.md").split("Useful Options (CLI)")[1].split("\n### ")[0]
    explained = set(re.findall(r"^\| `(--[a-z-]+)", table, re.M))
    # The mode is explained above the profiles too, and stays in the table.
    offered |= {"--production", "--development"}
    reading = SETUP.read_text("utf-8").split("while [[ $# -gt 0 ]]; do")[1]
    reading = reading.split("\n    esac")[0]
    read = set(re.findall(r"^ {8}(--[a-z-]+)(?:=\*)?[)|]", reading, re.M))
    assert read == offered | set(NOT_IN_HELP)
    assert explained == offered - set(NOT_IN_README)


DELETES = re.compile(
    r"(?:over ?writ|eras|delet|destroy|wip|drop|empty|from scratch|not on production)",
    re.I,
)


def _says_that_force_deletes(sentence: str) -> bool:
    return bool(
        re.search(r"nettrades-setup\.sh[^\n]*--force|(?<![\w-])`?--force`?", sentence)
        and DELETES.search(sentence)
        and "--reset-data" not in sentence
        and not re.search(r"\bkeeps?\b|\bstays?\b", sentence)
    )


def test_no_page_says_that_force_deletes_the_data():
    """--force repeats the installation and keeps the data (#488).

    A page that says something else frightens people away from an update, and
    AI agents build on it.
    """
    assert _says_that_force_deletes("The --force overwrites everything.")
    assert not _says_that_force_deletes("`--force` repeats it. The data stays.")
    wrong = []
    for page in PAGES:
        for number, line in enumerate(text_of(page).splitlines(), 1):
            for sentence in re.split(r"(?<=[.!?:])\s+", line):
                if _says_that_force_deletes(sentence):
                    wrong.append(f"{page}:{number}: {sentence.strip()[:120]}")
    assert not wrong, "\n".join(wrong)


# --- Pages that draw an earlier design --------------------------------------

DIAGRAM = re.compile(r"^```mermaid\n(.*?)^```", re.M | re.S)
NOTE = re.compile(r"^(?:> )?\*\*(?:Status|Availability|Direction)\b", re.M)
# Odoo is in these diagrams because it is one of the services today, or one of
# the connected systems. They don't draw it as the platform's core.
ODOO_BELONGS = {
    "docs/developer/connector-architecture.md": "one of the connected systems",
}


def test_a_page_that_draws_odoo_says_what_it_is():
    """ADR-043: the platform's core leaves Odoo.

    Many diagrams are older than that and have Odoo in the middle. Each needs
    a note above it, so that nobody builds the design it shows.
    """
    wrong, drawn = [], set()
    for page in PAGES:
        text = text_of(page)
        first = next(
            (d for d in DIAGRAM.finditer(text) if re.search("odoo", d.group(1), re.I)),
            None,
        )
        if not first:
            continue
        drawn.add(page)
        if page not in ODOO_BELONGS and not NOTE.search(text, 0, first.start()):
            wrong.append(f"{page}:{line_of(text, first.start())}")
    assert not wrong, "no status note above the diagram:\n" + "\n".join(wrong)
    assert set(ODOO_BELONGS) <= drawn, "an exception is no longer needed"
