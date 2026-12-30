"""#617, ADR-048 decision 5: a NODE gets its models from the Coordinator.

What a NODE does with the answers is tested with the daemon
(nettrades-node/internal/coordlink and internal/models).
"""

from __future__ import annotations

import asyncio
import hashlib

import pytest
from psycopg.types.json import Jsonb

import cluster_models as cm
import gguf_files as gguf
import node_models as nm
import node_tls
import test_node_enrolment as base
from test_node_enrolment import KEY, new_key, q

infra = base.infra
LIST, FILE = "/nodes/models", "/nodes/models/file"


@pytest.fixture
def server(infra, tmp_path, monkeypatch):
    """A Coordinator with two models for chat, and what else may be there."""
    folder = tmp_path / "models"
    folder.mkdir()
    monkeypatch.setattr(cm, "FOLDER", folder)
    monkeypatch.setattr(nm, "shelf", nm.Shelf())
    monkeypatch.setattr(nm, "CHUNK", 1000)
    models = []

    def add(file, *, known=True, files=1, **made):
        gguf.write(folder / file, **made)
        with (folder / file).open("ab") as f:
            f.write(file.encode() * 300)
        data = (folder / file).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        models.append(
            {
                "file": file,
                "bytes": len(data),
                "files": files,
                "sha256": digest if known else None,
                "used_by": [],
            }
        )
        return data, digest

    one = add("One-Q4_K_M.gguf")
    two = add("acme/two.gguf")
    add("still-counting.gguf", known=False)
    add("for-search.gguf", architecture="bert")
    (folder / "notes.gguf").write_bytes(b"no model")
    models.append(
        {"file": "notes.gguf", "bytes": 8, "files": 1, "sha256": "9" * 64}
        | {"used_by": []}
    )
    known = {"id": "one", "name": "Model One", "quant": "Q4_K_M", "file": "x.gguf"}
    known |= {"licence": "Apache-2.0", "sha256": one[1], "bytes": 1}
    report = {"models": models, "catalogue": [known], "download": None}
    q(
        infra,
        "UPDATE nettrades_model_store SET report = %s, reported_at = now() RETURNING true",
        Jsonb(report),
    )
    return {"one": one, "two": two, "folder": folder}


class Node:
    def __init__(self, client):
        self.c = client
        self.priv, public = new_key()
        self.key = base._enrol(client, public)["node_key"]

    def ask(self, path, payload):
        return base._signed_post(self.c, self.priv, self.key, payload, path)

    def get(self, digest, start=0):
        return self.ask(FILE, {"sha256": digest, "start": start})


def test_a_node_sees_what_it_can_run_and_gets_it(
    monkeypatch, infra, pg_database, server
):
    (one, digest_one), (two, digest_two) = server["one"], server["two"]
    with base._client(monkeypatch, infra, pg_database) as c:
        node = Node(c)
        r = node.ask(LIST, {})
        assert r.status_code == 200, r.text
        assert r.json()["models"] == [
            {
                "sha256": digest_one,
                "filename": "One-Q4_K_M.gguf",
                "name": "Model One",
                "quant": "Q4_K_M",
                "licence": "Apache-2.0",
                "size_bytes": len(one),
            },
            {
                "sha256": digest_two,
                "filename": "two.gguf",
                "name": "two",
                "quant": "",
                "licence": "",
                "size_bytes": len(two),
            },
        ]
        whole = node.get(digest_one)
        assert whole.status_code == 200 and whole.content == one
        assert whole.headers["content-length"] == str(len(one))
        rest = node.get(digest_two, 1500)
        assert rest.status_code == 206 and rest.content == two[1500:]
        size = len(two)
        assert rest.headers["content-range"] == f"bytes 1500-{size - 1}/{size}"
        end = node.get(digest_two, size)
        assert end.status_code == 416
        assert end.headers["content-range"] == f"bytes */{size}"
    assert not nm.shelf.now  # every place was given back


def test_only_a_node_of_the_organisation_is_answered(
    monkeypatch, infra, pg_database, server
):
    digest = server["one"][1]
    wanted = {"sha256": digest, "start": 0}
    with base._client(monkeypatch, infra, pg_database) as c:
        node = Node(c)
        for path, body in ((LIST, {}), (FILE, wanted)):
            assert c.post(path, json=body).status_code == 401
            assert c.post(path, json=body, headers=KEY).status_code == 401
            # Signed for another request.
            token = base.ne.sign_heartbeat(node.priv, node.key, b'{"gpu_count": 1}')
            signed = {"Authorization": f"Bearer {token}"}
            assert c.post(path, json=body, headers=signed).status_code == 401
            other, _ = new_key()
            r = base._signed_post(c, other, node.key, body, path)
            assert r.status_code == 401
        assert node.get(digest).status_code == 200
        assert c.post(f"/nodes/{node.key}/revoke", headers=KEY).status_code == 200
        assert node.get(digest).status_code == 401
        assert node.ask(LIST, {}).status_code == 401


def test_only_over_the_listener_for_nodes(monkeypatch, infra, pg_database, server):
    assert {LIST, FILE} <= {*node_tls.NODE_PATHS}
    with base._client(monkeypatch, infra, pg_database) as c:
        node = Node(c)
    with base._client(monkeypatch, infra, pg_database, node_tls_listener=False) as c:
        node.c = c
        assert node.ask(LIST, {}).status_code == 403
        assert node.get(server["one"][1]).status_code == 403


@pytest.mark.parametrize(
    "asked",
    [
        {"sha256": "../One-Q4_K_M.gguf"},
        {"sha256": "A" * 64},
        {"sha256": "1" * 64, "start": -1},
        {"sha256": "1" * 64, "file": "One-Q4_K_M.gguf"},
        {},
    ],
)
def test_a_model_is_named_by_its_checksum_only(
    monkeypatch, infra, pg_database, server, asked
):
    with base._client(monkeypatch, infra, pg_database) as c:
        assert Node(c).ask(FILE, asked).status_code == 422


def test_what_is_not_offered_is_not_there(monkeypatch, infra, pg_database, server):
    (server["folder"] / "acme" / "two.gguf").write_bytes(b"another file now")
    with base._client(monkeypatch, infra, pg_database) as c:
        node = Node(c)
        assert node.get("1" * 64).status_code == 404
        assert node.get("9" * 64).status_code == 404  # not a model
        assert node.get(server["two"][1]).status_code == 404
        assert node.get(server["one"][1]).status_code == 200


def test_the_rule_for_models_counts_here_too(monkeypatch, infra, pg_database, server):
    digest = server["two"][1]
    rule = {"choice": "listed", "models": [{"name": "Two", "sha256": digest}]}
    policy = {
        "api_formats": {"chat_completions": True, "responses": True, "messages": True},
        "mode_lapse_seconds": 900,
        "model_source": "cache",
        "own_models": rule,
    }
    with base._client(monkeypatch, infra, pg_database) as c:
        node = Node(c)
        assert len(node.ask(LIST, {}).json()["models"]) == 2
        assert c.put("/node-policy", headers=KEY, json=policy).status_code == 200
        assert [m["sha256"] for m in node.ask(LIST, {}).json()["models"]] == [digest]
        assert node.get(server["one"][1]).status_code == 404
        assert node.get(digest).status_code == 200


def test_many_at_once_are_asked_to_come_back(monkeypatch, infra, pg_database, server):
    digest = server["one"][1]
    with base._client(monkeypatch, infra, pg_database) as c:
        node = Node(c)
        nm.shelf.now[node.key] = nm.FOR_EACH
        r = node.get(digest)
        assert r.status_code == 503 and int(r.headers["retry-after"]) > 0
        nm.shelf.now.clear()
        nm.shelf.now["others"] = nm.AT_ONCE
        assert node.get(digest).status_code == 503
        nm.shelf.now.clear()
        assert node.get(digest).status_code == 200


def test_a_server_without_a_report_offers_nothing(monkeypatch, infra, pg_database):
    monkeypatch.setattr(nm, "shelf", nm.Shelf())
    with base._client(monkeypatch, infra, pg_database) as c:
        assert Node(c).ask(LIST, {}).json() == {"models": []}


def test_a_node_that_goes_away_gives_its_place_back(server, monkeypatch):
    """The answer ends in the middle, and the file is closed."""
    data, digest = server["one"]
    model = {"sha256": digest, "file": "One-Q4_K_M.gguf", "size_bytes": len(data)}

    async def offered(_pool):
        return [model]

    async def go():
        monkeypatch.setattr(nm.shelf, "offered", offered)
        answer = await nm.shelf.send(None, "nd-1", digest, 0)
        assert nm.shelf.now == {"nd-1": 1}
        sent = []

        async def send(message):
            sent.append(message)
            if len(sent) == 3:
                raise OSError("gone")

        async def receive():
            await asyncio.sleep(60)

        with pytest.raises(BaseException):
            await answer({"type": "http", "asgi": {}}, receive, send)
        assert len(sent) == 3 and not nm.shelf.now

    asyncio.run(go())
