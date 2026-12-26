"""The Coordinator installs only the Python packages that its code uses (#569).

Every package in src/core/requirements.txt is imported by the code in the
Coordinator's images, or is on the list below with the reason.
"""

from __future__ import annotations

import ast
import re

from conftest import REPO

REQUIREMENTS = REPO / "src/core/requirements.txt"

# Packages whose import has another name than the package.
IMPORTED_AS = {
    "langgraph-checkpoint-postgres": "langgraph.checkpoint.postgres",
    "opencv-python-headless": "cv2",
    "paho-mqtt": "paho",
    "pyjwt": "jwt",
    "python-dotenv": "dotenv",
}

# Packages that the platform needs although its code doesn't import them.
NEEDED_BY_ANOTHER = {
    "jinja2": "fastapi.templating shows the pages of the web interface with it",
    "python-multipart": "FastAPI reads forms and uploaded files with it",
}


def packages() -> list[str]:
    names = []
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        found = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line.strip())
        if found:
            names.append(re.sub(r"[-_.]+", "-", found.group()).lower())
    return names


def imports() -> set[str]:
    """Every module that the code of the images imports, with its parents."""
    found = set()
    for top in ("src/core", "deploy/docker/nettrades-ui/app"):
        for path in (REPO / top).rglob("*.py"):
            parts = path.relative_to(REPO).parts
            if "tests" in parts or any(p.startswith(".") for p in parts):
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    modules = [node.module]
                else:
                    continue
                for module in modules:
                    pieces = module.split(".")
                    found |= {".".join(pieces[:n]) for n in range(1, len(pieces) + 1)}
    return found


def test_every_package_is_used():
    used = imports()
    unused = [
        name
        for name in packages()
        if name not in NEEDED_BY_ANOTHER
        and IMPORTED_AS.get(name, name.replace("-", "_")) not in used
    ]
    assert not unused, f"no code imports these packages: {unused}"


def test_the_lists_name_only_packages_that_are_installed():
    assert not (set(IMPORTED_AS) | set(NEEDED_BY_ANOTHER)) - set(packages())
