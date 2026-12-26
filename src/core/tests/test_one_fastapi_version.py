"""The Coordinator's image, its web pages and CI use one FastAPI version.

CI installs requirements-dev.txt after src/core/requirements.txt, and the
images install the latter, so CI tests what the images run only when both
name the same version.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, FastAPI

from conftest import REPO
from identity import access

FILES = (
    "src/core/requirements.txt",
    "requirements/requirements-dev.txt",
)


def test_every_file_names_the_same_version():
    found = {
        f: re.findall(
            r"^fastapi==(\S+)", (REPO / f).read_text(encoding="utf-8"), re.MULTILINE
        )
        for f in FILES
    }
    assert len(found[FILES[0]]) == 1, found
    assert len({tuple(v) for v in found.values()}) == 1, found


def test_no_requirements_file_is_taken_for_a_generated_one():
    """Dependabot would replace x.txt by what it makes from an x.in."""
    assert not list((REPO / "requirements").glob("*.in"))
    assert not list((REPO / "src/core").glob("*.in"))


def test_the_image_takes_the_version_from_requirements_txt():
    image = (REPO / "deploy/docker/Dockerfile.langgraph").read_text(encoding="utf-8")
    assert "requirements.txt" in image
    assert not re.search(r"^[^#\n]*fastapi", image, re.MULTILINE)


def test_every_route_finds_the_routes_of_an_included_router():
    """With their full paths and what they declare, in any FastAPI version."""

    def marked():
        pass

    marked.accepts_application_key = True
    inner, outer, app = APIRouter(), APIRouter(prefix="/outer"), FastAPI()

    @inner.get("/deep", dependencies=[Depends(marked)])
    def deep():
        return 1

    @app.get("/plain")
    def plain():
        return 1

    outer.include_router(inner, prefix="/inner")
    app.include_router(outer, prefix="/v1")
    routes = {
        r.path: access.accepts_application_key(r)
        for r in access.every_route(app.routes)
        if getattr(r, "path", "").startswith(("/v1", "/plain"))
    }
    assert routes == {"/v1/outer/inner/deep": True, "/plain": False}
