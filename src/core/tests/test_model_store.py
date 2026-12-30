"""#617: the models on the server, for the Coordinator's administrator.

The program on the server is tested in test_model_console.py. Here: which orders
are taken and which are refused with the reason, that a model in use stays, who
may see and who may change, and what is recorded.
"""

from __future__ import annotations

import json

import pytest

import model_store
import server_orders
import test_application_keys as keys
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in

coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture
OFFERED = {"id": "small", "name": "Small", "file": "small.gguf", "bytes": 5}
SPEECH = {"on": True, "model": "old", "models": [{"id": "old"}, {"id": "new"}]}
GOING = {"model": "small", "name": "Small", "state": "runs", "bytes": 1, "size": 5}


def there(file, *used_by):
    return {"file": file, "bytes": 5, "files": 1, "used_by": list(used_by)}


def come(dsn, **changed):
    said = {"models": [], "catalogue": [OFFERED], "download": None, "result": None}
    said["speech"] = SPEECH
    raw = model_store.read_report(json.dumps(said | changed).encode())
    return run(dsn, lambda p: model_store.exchange(p, raw))["order"]


@pytest.fixture
def console(coordinator):
    client, dsn = coordinator
    come(dsn)
    return client, dsn, sign_in(client, dsn, "ada", "admin")[0]


def order(console, what, model=None):
    client, _, admin = console
    body = {"what": what, **({"model": model} if model else {})}
    return client.post("/model-store/orders", headers=admin, json=body)


def refused(console, what, model=None):
    r = order(console, what, model)
    assert r.status_code == 409, r.text
    return r.json()["detail"]


def test_from_the_order_to_the_model(console):
    client, dsn, admin = console
    r = order(console, "get", "small")
    assert r.status_code == 202, r.text
    assert (r.json()["asked"]["what"], r.json()["asked"]["model"]) == ("get", "small")
    assert "an order already" in refused(console, "get", "small")
    given = come(dsn)
    assert (given["what"], given["model"]) == ("get", "small")
    done = {"id": given["id"], "what": "get", "model": "small", "ok": True}
    assert come(dsn, result=done, download=GOING) is None
    seen = client.get("/model-store", headers=admin).json()
    assert seen["asked"] is None and seen["result"]["ok"]
    assert seen["report"]["download"]["bytes"] == 1
    assert "one model" in refused(console, "get", "small")
    assert "going on" in refused(console, "go_on")
    assert order(console, "pause").status_code == 202
    come(dsn, models=[there("small.gguf")])
    assert "already" in refused(console, "get", "small")


def test_another_speech_model(console):
    _, dsn, _ = console
    assert "already" in refused(console, "speech", "old")
    assert order(console, "speech", "small").status_code == 422
    assert order(console, "speech").status_code == 422
    assert order(console, "speech", "new").status_code == 202
    given = come(dsn)
    assert (given["what"], given["model"]) == ("speech", "new")
    done = {"id": given["id"], "ok": True}
    starts = GOING | {"model": "new", "state": "starts"}
    come(dsn, result=done, download=starts)
    assert "one model" in refused(console, "speech", "new")
    for what in ("pause", "cancel", "go_on"):
        assert "starts with them" in refused(console, what)
    come(dsn, speech=SPEECH | {"on": False})
    assert "turned off" in refused(console, "speech", "new")
    # It didn't work with it: the administrators hear so.
    come(dsn, download=starts | {"state": "failed", "code": "speech_fails"})
    told = rows(
        dsn, "SELECT title FROM nettrades_notification WHERE kind = 'job_failed'"
    )
    assert [r[0] for r in told] == [
        "The speech service didn't start with the new model"
    ]


def test_a_report_from_before_an_update(console):
    """The page waits for the next one."""
    client, dsn, admin = console
    execute(dsn, "UPDATE nettrades_model_store SET report = report - 'speech'")
    seen = client.get("/model-store", headers=admin)
    assert seen.status_code == 200 and seen.json()["server"] is False
    assert "hasn't come yet" in refused(console, "get", "small")
    come(dsn)
    assert client.get("/model-store", headers=admin).json()["server"] is True


def test_a_model_in_use_stays(console):
    client, dsn, _ = console
    come(dsn, models=[there("a.gguf"), there("b.gguf", "engine"), there("c.gguf")])
    execute(
        dsn,
        "INSERT INTO nettrades_rpc_cluster (name, model_file, model)"
        " VALUES ('office', 'a.gguf', 'a')",
    )
    assert refused(console, "delete", "a.gguf").endswith("a cluster: office")
    assert "an engine" in refused(console, "delete", "b.gguf")
    # A cluster is set to it after the order was given.
    assert order(console, "delete", "c.gguf").status_code == 202
    execute(dsn, "UPDATE nettrades_rpc_cluster SET model_file = 'c.gguf', model = 'c'")
    assert come(dsn, models=[there("c.gguf")]) is None
    seen = run(dsn, model_store.overview)
    assert (seen["result"]["code"], seen["result"]["detail"]) == ("in_use", "office")
    assert seen["asked"] is None
    assert seen["report"]["models"][0]["cluster"] == "office"


@pytest.mark.parametrize(
    "body",
    [
        {"what": "run"},
        {"what": "get"},
        {"what": "get", "model": "https://elsewhere.example/x.gguf"},
        {"what": "delete", "model": "../.env"},
        {"what": "pause", "model": "small"},
        {"what": "get", "model": "small", "site": "x"},
        {"model": "small"},
        {"what": "get", "model": "example/small.gguf"},
        {"what": "get", "model": "example/../small.gguf"},
        {"what": "get", "model": "example/Small/part/small.gguf"},
        {"what": "get", "model": "small", "words": "small"},
        {"what": "files"},
        {"what": "files", "model": "https://elsewhere.example/x"},
        {"what": "files", "model": "small"},
        {"what": "search"},
        {"what": "search", "words": "  "},
        {"what": "search", "words": "x" * 101},
        {"what": "search", "words": "a\0b"},
        {"what": "search", "words": "small", "model": "small"},
    ],
)
def test_what_is_no_order(console, body):
    client, dsn, admin = console
    r = client.post("/model-store/orders", headers=admin, json=body)
    assert r.status_code == 422, r.text
    assert come(dsn) is None


def test_an_order_is_taken_back_or_forgotten(console):
    client, dsn, admin = console
    r = client.delete("/model-store/orders", headers=admin)
    assert r.status_code == 409
    order(console, "get", "small")
    r = client.delete("/model-store/orders", headers=admin)
    assert r.status_code == 200 and r.json()["asked"] is None
    assert come(dsn) is None
    order(console, "get", "small")
    execute(dsn, "UPDATE nettrades_model_store SET asked_at = now() - interval '2 d'")
    assert come(dsn) is None
    assert client.get("/model-store", headers=admin).json()["asked"] is None


def test_who_may_see_who_may_change_and_what_is_recorded(console):
    client, dsn, admin = console
    for role, sees in (("operator", 200), ("auditor", 200), ("member", 403)):
        who = sign_in(client, dsn, role, role)[0]
        r = client.get("/model-store", headers=who)
        assert r.status_code == sees, role
        assert sees == 403 or r.json()["may_change"] is False
        body = {"what": "get", "model": "small"}
        r = client.post("/model-store/orders", headers=who, json=body)
        assert r.status_code == 403, role
        assert client.delete("/model-store/orders", headers=who).status_code == 403
    assert client.get("/model-store").status_code == 401
    assert client.get("/model-store", headers=SERVICE).json()["may_change"]
    order(console, "get", "small")
    client.delete("/model-store/orders", headers=admin)
    said = rows(
        dsn,
        "SELECT action, target FROM nettrades_audit WHERE domain = 'model' ORDER BY id",
    )
    assert [tuple(r) for r in said] == [("get", "small"), ("take_back", "get")]


def test_a_search_and_a_model_that_it_found(console):
    client, dsn, admin = console
    body = {"what": "search", "words": " small   model "}
    r = client.post("/model-store/orders", headers=admin, json=body)
    assert r.status_code == 202, r.text
    assert r.json()["asked"]["words"] == "small model"
    given = come(dsn)
    assert (given["what"], given["words"]) == ("search", "small model")
    found = [{"repo": "example/Small", "downloads": 1, "licence": "mit"}]
    come(dsn, result=given | {"ok": True, "found": found})
    seen = client.get("/model-store", headers=admin).json()
    assert seen["result"]["found"] == found
    # Looking goes on during a download; another download doesn't.
    come(dsn, download=GOING)
    assert order(console, "files", "example/Small").status_code == 202
    given = come(dsn, download=GOING)
    come(dsn, result=given | {"ok": True, "files": []}, download=GOING)
    assert "one model" in refused(console, "get", "example/Small/new.gguf")
    come(dsn, models=[there("small.gguf")])
    assert "this file name" in refused(console, "get", "example/Small/small.gguf")
    assert order(console, "get", "example/Small/new.gguf").status_code == 202
    said = rows(
        dsn,
        "SELECT action, target FROM nettrades_audit WHERE domain = 'model' ORDER BY id",
    )
    assert [tuple(r) for r in said] == [
        ("search", "small model"),
        ("files", "example/Small"),
        ("get", "example/Small/new.gguf"),
    ]


def test_a_failed_download_is_told_once(console):
    _, dsn, _ = console
    failed = GOING | {"state": "failed", "code": "away"}
    for going in (GOING, failed, failed, None):
        come(dsn, download=going)
    told = rows(
        dsn, "SELECT title, body FROM nettrades_notification WHERE kind = 'job_failed'"
    )
    assert [tuple(r) for r in told] == [("A model wasn't downloaded", "Small")]


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"[]",
        b'{"models": []}',
        b'{"models": [{"file": 1, "used_by": []}], "catalogue": [], "download": null}',
        b'{"models": [], "catalogue": [], "download": null, "result": {}}',
        b'{"models": [], "catalogue": [], "download": null}',
        b'{"models": [], "catalogue": [], "download": null, "speech": {"on": 1}}',
        b" " * (server_orders.MAX_REPORT + 1),
    ],
)
def test_what_is_no_report(raw):
    with pytest.raises(model_store.Invalid):
        model_store.read_report(raw)
