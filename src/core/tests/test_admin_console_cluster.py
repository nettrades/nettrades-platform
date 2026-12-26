"""nettrades-ui: the RPC cluster in the admin console (#480).

The console shows one cluster, the one that is started, and starts and stops
it by its id. It asks the Coordinator as the person who is signed in, for their
role and the record of changes, and passes the Coordinator's reason
on when it refuses: it is written for administrators.
"""

import importlib
import sys
import types

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"


@pytest.fixture(scope="module")
def admin_mod():
    # Same private package name as test_admin_and_registration_validation.py.
    pkg = types.ModuleType("ui_app")
    pkg.__path__ = [str(UI / "app")]
    sys.modules["ui_app"] = pkg
    return importlib.import_module("ui_app.admin")


@pytest.fixture()
def console(admin_mod, monkeypatch):
    """The console, and a Coordinator that gives the next answer and
    remembers what it was asked."""
    asked, answer = [], {"status": 200, "json": {}}

    def coordinator(request):
        assert request.headers["Authorization"] == "Bearer the-persons-token"
        assert "X-API-Key" not in request.headers
        asked.append(f"{request.method} {request.url.path}")
        return httpx.Response(answer["status"], json=answer["json"])

    client = httpx.AsyncClient
    monkeypatch.setattr(
        admin_mod.httpx,
        "AsyncClient",
        lambda **k: client(transport=httpx.MockTransport(coordinator), **k),
    )
    api = FastAPI()
    api.include_router(admin_mod.router)

    # As the sign-in makes it.
    def ada(request: Request):
        request.state.token = "the-persons-token"
        return {"id": "prn_1", "name": "ada", "roles": ["operator"], "is_admin": False}

    api.dependency_overrides[admin_mod.require_console] = ada
    return types.SimpleNamespace(http=TestClient(api), asked=asked, answer=answer)


@pytest.mark.parametrize(
    "clusters, shown",
    [
        ([], None),
        ([{"id": 3, "running": False}, {"id": 8, "running": False}], 3),
        ([{"id": 3, "running": False}, {"id": 8, "running": True}], 8),
    ],
)
def test_it_shows_the_cluster_that_is_started(console, clusters, shown):
    console.answer["json"] = {"clusters": clusters}
    cluster = console.http.get("/admin/api/cluster").json()["cluster"]
    assert (cluster and cluster["id"]) == shown
    assert console.asked == ["GET /rpc-clusters"]


@pytest.mark.parametrize("action", ["start", "stop"])
def test_it_starts_and_stops_the_cluster_that_was_named(console, action):
    console.answer["json"] = {"id": 8}
    r = console.http.post(f"/admin/api/cluster/8/{action}")
    assert r.json() == {"id": 8}
    assert console.asked == [f"POST /rpc-clusters/8/{action}"]


def test_a_refusal_carries_the_coordinators_own_reason(console):
    why = "acme needs 40.0 GB of graphics memory. The cluster has no computers yet."
    console.answer.update(status=409, json={"detail": {"error": why}})
    assert console.http.post("/admin/api/cluster/8/start").json() == {"error": why}


@pytest.mark.parametrize("body", [{"detail": "Not authenticated"}, ["?"], {}])
def test_any_other_failure_is_said_by_its_number(console, body):
    console.answer.update(status=401, json=body)
    said = {"error": "The Coordinator answered HTTP 401."}
    assert console.http.get("/admin/api/cluster").json() == said


@pytest.mark.parametrize(
    "path", ["8/delete", "8/restart", "x/start", "8%2F..%2F3/start"]
)
def test_nothing_else_is_passed_on(console, path):
    assert console.http.post(f"/admin/api/cluster/{path}").status_code in (404, 422)
    assert console.asked == []
