"""The formatters are the same version wherever they run (#627): in the
development requirements, in CI and in the pre-commit hooks. Another version
can sort or wrap lines differently, and then a file that is right on one
computer is wrong on the next."""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("tool", ["black", "isort"])
def test_a_formatter_has_one_version(tool):
    def pinned(path):
        found = re.findall(rf"\b{tool}==([\d.]+)", (REPO / path).read_text())
        assert len(found) == 1, (path, found)
        return found[0]

    hooks = (REPO / ".pre-commit-config.yaml").read_text()
    versions = {
        "requirements": pinned("requirements/requirements-dev.txt"),
        "ci": pinned(".github/workflows/ci-cd.yml"),
        "pre-commit": re.search(rf"/{tool}\n\s+rev: ([\d.]+)", hooks).group(1),
    }
    assert len(set(versions.values())) == 1, versions
