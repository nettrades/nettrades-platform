"""Changes through the Connector Gateway (#293): nettrades-connectors/.

- what real Odoos 18 and 20 answered (data/odoo_changes.json) gives the same
  with each: what a change would do, the change, and why one isn't possible;
- nothing is made without what the person has seen, and nothing when the
  record is another by then;
- a request that changes something is sent once, and when its answer gets lost
  nobody says that it was made, or that it wasn't;
- values are never cut or left out: what doesn't fit is refused."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from gateway_world import CHANGED, KEY
from gateway_world import Odoo as SmallOdoo
from gateway_world import OpenBao, Tape

from adapters import ADAPTERS  # isort: skip
from adapters.odoo import WRITES, Odoo  # isort: skip
from gateway.app import create_app  # isort: skip
from gateway.capabilities import CAPABILITIES, CHANGES, wanted  # isort: skip
from gateway.errors import ConnectorError  # isort: skip

UPDATE, CREATE = "crm.leads.update", "crm.leads.create"
NEW_NAME = {"id": 7, "name": "New office"}


@pytest.mark.parametrize("user", ("WRITER", "READER"))
@pytest.mark.parametrize("version", ("18", "20"))
def test_real_ones_answer_the_same(version, user):
    tape = Tape(version, user)
    login = {"WRITER": "nt-writer", "READER": "nt-reader"}[user]

    async def main():
        system = Odoo(
            {"endpoint": "https://erp.example.org", "database": f"nt{version}"}
            | {"user": login, "api_key": user},
            transport=httpx.MockTransport(tape),
        )
        for step, *what, answer in CHANGED[version][user]["calls"]:
            args = [what[0], wanted(*what)] if what else []
            try:
                said = await getattr(system, step)(*args)
            except ConnectorError as e:
                said = {"error": e.kind, "message": str(e)}
            assert said == answer, (step, what)

    asyncio.run(main())
    assert not tape.left


def test_what_is_sent_is_text_and_not_html():
    (sent,) = [
        a["body"]["vals_list"][0]
        for a in CHANGED["20"]["WRITER"]["http"]
        if a["path"].endswith("crm.lead/create")
    ]
    assert sent["description"] == "<p>one &lt;i&gt;<br/>two &amp; three</p>"
    assert sent["name"] == "Zürich <b>office</b>"  # not a field with HTML


def test_every_change_has_a_way():
    assert set(CHANGES) == set(WRITES)
    for name, c in CHANGES.items():
        w = WRITES[name]
        into = {w.into[0]} if w.into else set()
        assert set(c.takes) == set(w.fields) | into | (
            {"id"} if name.endswith(".update") else set()
        )
        # The Coordinator goes by the last word.
        assert name.rpartition(".")[2] in ("create", "update")


@pytest.mark.parametrize(
    "name, args",
    [
        ("crm.leads.search", {}),
        ("crm.leads.delete", {"id": 1}),
        (None, {}),
        (CREATE, []),
        (CREATE, {}),
        (CREATE, {"name": " "}),
        (CREATE, {"name": "a\nb"}),
        (CREATE, {"name": "x" * 201}),
        (CREATE, {"name": "x", "description": "x" * 4001}),
        (CREATE, {"name": "x", "user_id": 1}),
        (UPDATE, {"name": "x"}),
        (UPDATE, {"id": 7}),
        (UPDATE, {"id": True, "name": "x"}),
        (UPDATE, {"id": 7, "expected_revenue": -1}),
        (UPDATE, {"id": 7, "expected_revenue": float("nan")}),
        (UPDATE, {"id": 7, "expected_revenue": True}),
        (UPDATE, {"id": 7, "deadline": "tomorrow"}),
        (UPDATE, {"id": 7, "deadline": 20270101}),
    ],
)
def test_what_does_not_fit_is_refused(name, args):
    with pytest.raises(ConnectorError) as e:
        wanted(name, args)
    assert e.value.kind == "invalid"


# -----------------------------------------------------------------------------
# The service
# -----------------------------------------------------------------------------
@pytest.fixture
def world(tmp_path, monkeypatch):
    """(rules, Odoo, ask): ask(body, path) gives (status, answer)."""
    (tmp_path / "token").write_text(OpenBao.READER)
    (tmp_path / "key").write_text(KEY)
    monkeypatch.setenv("OPENBAO_TOKEN_FILE", str(tmp_path / "token"))
    monkeypatch.setenv("GATEWAY_KEY_FILE", str(tmp_path / "key"))
    bao, system = OpenBao(), SmallOdoo("19")
    at = "nettrades-connections/erp"
    rules = {"enabled": True, "capabilities": [UPDATE, CREATE, "crm.leads.search"]}
    bao.kv[f"{at}/rules"] = [rules]
    bao.kv[f"{at}/access"] = [
        {"kind": "odoo", "endpoint": "https://erp.example.org", "database": "nt19"}
        | {"user": "", "api_key": "READER", "ca": ""}
    ]
    app = create_app(
        transport=httpx.MockTransport(bao), systems=httpx.MockTransport(system)
    )

    def ask(*bodies, path="change", between=lambda: None):
        async def main():
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app),
                    base_url="http://gateway",
                    headers={"Authorization": f"Bearer {KEY}"},
                ) as c:
                    said = []
                    for body in bodies:
                        r = await c.post(f"/v1/connections/erp/{path}", json=body)
                        said.append((r.status_code, r.json()))
                        between()
                    return said

        return asyncio.run(main())

    return rules, system, ask


def to(args, seen=None, capability=UPDATE):
    return {"capability": capability, "arguments": args, "seen": seen}


SEEN = {
    "record": {"id": 7, "name": "Office"},
    "fields": [{"name": "name", "old": "Office", "new": "New office"}],
}


def test_first_it_only_looks_and_then_it_is_made_once(world):
    _, system, ask = world
    assert ask(to(NEW_NAME)) == [(200, SEEN)]
    assert system.changes == []
    assert ask(to(NEW_NAME, SEEN)) == [(200, {"id": 7, "name": "New office"})]
    (change,) = system.changes
    assert change == (
        "crm.lead",
        "write",
        {"ids": [7], "vals": {"name": "New office"}},
    )


def test_another_record_by_now_is_not_changed(world):
    _, system, ask = world
    system.records["crm.lead"][7]["name"] = "Somebody was here"
    ((status, said),) = ask(to(NEW_NAME, SEEN))
    assert (status, said["error"]["kind"]) == (409, "changed")
    for seen in ({}, SEEN | {"fields": []}, SEEN | {"record": None}):
        assert ask(to(NEW_NAME, seen))[0][0] == 409
    assert system.changes == []


def test_only_what_is_switched_on_and_that_counts_at_once(world):
    rules, system, ask = world
    seen = {"record": None, "fields": [{"name": "name", "old": None, "new": "x"}]}
    made = to({"name": "x"}, seen, CREATE)

    def off():
        rules["capabilities"] = [UPDATE]

    first, second = ask(made, made, between=off)
    assert first[0] == 200 and second[0] == 403
    rules["enabled"] = False
    assert ask(to(NEW_NAME, SEEN))[0][0] == 403
    assert len(system.changes) == 1


def test_the_two_ways_do_not_mix(world):
    """A change can't go the way of a question, or a question that of a change."""
    _, system, ask = world
    body = {"capability": UPDATE, "arguments": NEW_NAME}
    assert ask(body, path="call")[0][0] == 422
    assert ask(to({"text": "x"}, SEEN, "crm.leads.search"))[0][0] == 422
    assert ask({"capability": UPDATE, "arguments": NEW_NAME, "sure": 1})[0][0] == 422
    assert ask(to(NEW_NAME, "yes"))[0][0] == 422
    assert system.changes == []


def test_a_system_that_can_only_be_read(world, monkeypatch):
    _, _, ask = world

    class Reads:
        def __init__(self, access, transport=None):
            pass

        async def close(self):
            pass

    monkeypatch.setitem(ADAPTERS, "odoo", Reads)
    ((status, said),) = ask(to(NEW_NAME))
    assert (status, said["error"]["kind"]) == (502, "not_there")


def _breaks(r):
    raise httpx.ReadTimeout("no answer")


def _cut(r):
    raise httpx.RemoteProtocolError("cut off")


def _away(r):
    raise httpx.ConnectError("away")


@pytest.mark.parametrize(
    "answer, kind",
    [
        (_breaks, "unknown"),
        (_cut, "unknown"),
        (lambda r: httpx.Response(504, text="<html>"), "unknown"),
        (lambda r: httpx.Response(200, text="<html>"), "unknown"),
        (lambda r: httpx.Response(200, content=b"x" * 6_000_000), "unknown"),
        # Odoo's own words: it took all of it back.
        (lambda r: httpx.Response(500, json={"message": "SECRET"}), "bad_answer"),
        (lambda r: httpx.Response(422, json={"message": "SECRET"}), "refused"),
        (lambda r: httpx.Response(403, json={"message": "SECRET"}), "refused"),
        (lambda r: httpx.Response(404, json={"message": "SECRET"}), "changed"),
        # It never arrived, or wasn't taken.
        (_away, "unreachable"),
        (lambda r: httpx.Response(429), "busy"),
    ],
)
@pytest.mark.parametrize("name", (UPDATE, CREATE))
def test_nobody_says_more_than_they_know(world, answer, kind, name):
    _, system, ask = world
    sent = []

    def instead(r):
        if r.url.path.rpartition("/")[2] in ("write", "create"):
            sent.append(json.loads(r.content))
            return answer(r)
        system.instead = None
        try:
            return system(r)
        finally:
            system.instead = instead

    args = NEW_NAME if name == UPDATE else {"name": "x"}
    ((_, seen),) = ask(to(args, capability=name))
    system.instead = instead
    ((status, said),) = ask(to(args, seen, name))
    assert status >= 400 and said["error"]["kind"] == kind
    assert "SECRET" not in str(said)
    assert len(sent) == 1  # never a second time
    assert ("may have been made" in said["error"]["message"]) == (kind == "unknown")


def test_the_coordinator_knows_which_ones_change_something():
    """It goes by the last word, because it can't ask the gateway each time."""
    import connections

    assert [n for n in CAPABILITIES if connections.changes(n)] == []
    assert [n for n in CHANGES if not connections.changes(n)] == []
    assert connections.changes("something.new.nobody_knows")
