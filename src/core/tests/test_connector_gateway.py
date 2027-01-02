"""The Connector Gateway (#267, ADR-043): nettrades-connectors/.

- the Odoo adapter against what real Odoos 18, 19 and 20 have answered: the
  same rows from each, with exactly the fields of the capability;
- what may be asked: only what the rules in OpenBao switch on, with the
  arguments that a capability takes;
- every failure of the other system is one of the errors of errors.py, and
  neither a credential nor the other system's own words are in it;
- it starts without any connection, and without OpenBao."""

from __future__ import annotations

import asyncio
import logging
import re
import ssl

import httpx
import pytest

from gateway_world import KEY, RECORDED, ROOT
from gateway_world import Odoo as RecordedOdoo
from gateway_world import OpenBao

from gateway.capabilities import (  # isort: skip
    CAPABILITIES,
    CHANGES,
    MAX_ROWS,
    arguments,
)


from adapters import ADAPTERS, OWN  # isort: skip
from adapters.odoo import TABLES, Odoo, text_of  # isort: skip
from gateway.app import create_app  # isort: skip
from gateway.errors import KINDS, ConnectorError  # isort: skip

VERSIONS = sorted(RECORDED)


def run(work):
    return asyncio.run(work)


def odoo(version="19", server=None, **access):
    server = server or RecordedOdoo(version)
    access = {
        "endpoint": "https://erp.example.org",
        "database": f"nt{version}",
        "user": "nt-reader",
        "api_key": "READER",
    } | access
    return Odoo(access, transport=httpx.MockTransport(server))


# -----------------------------------------------------------------------------
# The adapter
# -----------------------------------------------------------------------------
@pytest.mark.parametrize("version", VERSIONS)
def test_the_same_questions_to_each_version(version):
    recorded = RECORDED[version]

    async def main():
        system = odoo(version)
        assert await system.test() == recorded["test"]
        for name, args, answer in recorded["calls"]:
            assert await system.call(name, arguments(name, args)) == answer, name

    run(main())
    asked = {name for name, _, _ in recorded["calls"]}
    assert asked == set(TABLES)
    assert set(CAPABILITIES) - asked == {
        "data.views.list",
        "data.views.query",
        "web.search",
    }
    for name, args, answer in recorded["calls"]:
        assert 1 <= len(answer["rows"]) <= args["limit"], name
        for row in answer["rows"]:
            assert tuple(row) == CAPABILITIES[name].returns, name
            assert row["id"] and (row.get("name") or name == "applicants.search")


def test_applicants_have_no_names():
    returns = set(CAPABILITIES["applicants.search"].returns)
    assert not returns & {"name", "email", "phone", "photo", "gender", "birthday"}
    for version in VERSIONS:
        asked = [
            a["body"]
            for a in RECORDED[version]["http"]
            if "hr.applicant" in f"{a['path']} {a['body']}"
        ]
        assert asked and not re.search("partner_name|email|phone", str(asked))


def test_only_questions():
    """Nothing but reading, whatever is asked."""
    for version in VERSIONS:
        for a in RECORDED[version]["http"]:
            method = a["path"].rpartition("/")[2]
            if a["path"] == "/jsonrpc":
                args = a["body"]["params"]["args"]
                method = args[4] if len(args) > 4 else a["body"]["params"]["method"]
            assert method in {
                "version_info",
                "context_get",
                "authenticate",
                "fields_get",
                "search_read",
                "read",
            }


@pytest.mark.parametrize("version", VERSIONS)
def test_a_user_with_few_rights_and_wrong_credentials(version):
    recorded = RECORDED[version]

    async def main():
        little = odoo(version, user="nt-little", api_key="LITTLE")
        found = await little.test()
        assert found == recorded["little"]
        assert found["capabilities"]["crm.leads.search"] == (
            "the Odoo user may not read CRM"
        )
        for what, change in (
            ("wrong_key", {"api_key": "WRONG"}),
            ("wrong_database", {"database": "nope"}),
        ):
            with pytest.raises(ConnectorError) as e:
                await odoo(version, **change).test()
            assert [e.value.kind, str(e.value)] == recorded[what]
            assert e.value.kind == "refused"

    run(main())


def test_what_is_remembered():
    """The version and the fields are asked for once in a while, not each time."""
    server, now = RecordedOdoo("19"), [0.0]

    async def main():
        system = odoo("19", server)
        system._clock = lambda: now[0]
        name, args, _ = RECORDED["19"]["calls"][0]
        for _ in range(3):
            await system.call(name, arguments(name, args))
        assert len(server.asked) == 2 + 3
        now[0] = 601.0
        await system.call(name, arguments(name, args))
        assert len(server.asked) == 2 + 3 + 3

    run(main())


def answers(status=200, **kw):
    """After the version, this answer to everything."""

    def answer(r):
        if r.url.path == "/web/webclient/version_info":
            info = {"server_version_info": ["saas~19.1", 0], "server_serie": "19.1"}
            return httpx.Response(200, json={"result": info})
        if isinstance(status, Exception):
            raise status
        return httpx.Response(status, **kw)

    return answer


SECRETS = "Traceback: the password of Ada is READER"


@pytest.mark.parametrize(
    "answer, kind, message",
    [
        (answers(500, json={"message": SECRETS, "debug": SECRETS}), "bad_answer", "500"),
        (answers(502, text=SECRETS), "unreachable", "isn't ready"),
        (answers(200, text=SECRETS), "bad_answer", ""),
        (answers(200, json=[1]), "bad_answer", ""),
        (answers(429, headers={"Retry-After": "7"}), "busy", "wait"),
        (answers(302, headers={"Location": "https://x"}), "bad_answer", "another"),
        (answers(200, content=b"[" + b" " * 6_000_000 + b"]"), "bad_answer", "long"),
        (answers(httpx.ConnectError(SECRETS)), "unreachable", "can't be reached"),
        (answers(httpx.ReadTimeout(SECRETS)), "unreachable", "in time"),
        (answers(httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]")),
         "unreachable", "certificate"),
        (lambda r: httpx.Response(200, text="<html>"), "bad_answer", "no Odoo"),
    ],
)  # fmt: skip
def test_whatever_goes_wrong_is_a_known_error(answer, kind, message):
    server = RecordedOdoo("19")
    server.instead = answer

    async def main():
        with pytest.raises(ConnectorError) as e:
            await odoo("19", server).call("contacts.search", {"limit": 5})
        assert e.value.kind == kind and message in str(e.value)
        assert "Ada" not in str(e.value) and "READER" not in str(e.value)
        assert e.value.retry_after == (7 if kind == "busy" else None)

    run(main())
    assert len({a["path"] for a in server.asked}) == len(server.asked) <= 2


def test_an_app_that_is_not_installed():
    server = RecordedOdoo("20")
    server.instead = answers(404, json={"name": "werkzeug.exceptions.NotFound"})

    async def main():
        with pytest.raises(ConnectorError, match="the app CRM isn't installed") as e:
            await odoo("20", server).call("crm.leads.search", {"limit": 5})
        assert e.value.kind == "not_there"

    run(main())


def test_one_system_is_not_asked_too_much_at_once():
    server, now, most = RecordedOdoo("19"), [0], [0]

    async def slow(r):
        now[0] += 1
        most[0] = max(most[0], now[0])
        await asyncio.sleep(0.01)
        now[0] -= 1
        return server(r)

    async def main():
        system = Odoo(
            {"endpoint": "https://erp.example.org", "api_key": "READER"}
            | {"database": "nt19"},
            transport=httpx.MockTransport(slow),
        )
        name, args, answer = RECORDED["19"]["calls"][0]
        args = arguments(name, args)
        await system.call(name, args)
        found = await asyncio.gather(*(system.call(name, args) for _ in range(60)))
        assert all(f == answer for f in found)

    run(main())
    assert most[0] == 8


def test_html_becomes_text():
    html = "<p>One&nbsp;&amp; two</p><script>x()</script><ul><li>a</li><li>b</li></ul>"
    assert text_of(html) == "One & two\na\nb"


def test_a_certificate_of_the_organisation():
    with pytest.raises(ConnectorError, match="can't be read"):
        odoo(ca="-----BEGIN CERTIFICATE-----\nno")
    # Without one, and with one, the certificate is always checked.
    from gateway.web import tls

    assert tls(None).verify_mode == ssl.CERT_REQUIRED
    assert tls(None).check_hostname


@pytest.mark.parametrize(
    "name, args",
    [
        ("crm.leads.delete", {}),
        (None, {}),
        ("crm.leads.search", []),
        ("crm.leads.search", {"domain": [["id", ">", 0]]}),
        ("crm.leads.search", {"limit": 0}),
        ("crm.leads.search", {"limit": MAX_ROWS + 1}),
        ("crm.leads.search", {"limit": True}),
        ("crm.leads.search", {"text": 5}),
        ("crm.leads.search", {"text": "x" * 201}),
        ("crm.leads.search", {"open_only": "yes"}),
        ("jobs.search", {"id": -1}),
        ("jobs.search", {"id": True}),
    ],
)
def test_arguments_that_are_not_valid(name, args):
    with pytest.raises(ConnectorError) as e:
        arguments(name, args)
    assert e.value.kind == "invalid"


# -----------------------------------------------------------------------------
# The service
# -----------------------------------------------------------------------------
@pytest.fixture
def world(tmp_path, monkeypatch):
    """(OpenBao, Odoo, ask): ask(method, path, body) in one event loop."""
    (tmp_path / "token").write_text(OpenBao.READER)
    (tmp_path / "key").write_text(KEY)
    monkeypatch.setenv("OPENBAO_TOKEN_FILE", str(tmp_path / "token"))
    monkeypatch.setenv("GATEWAY_KEY_FILE", str(tmp_path / "key"))
    bao, system = OpenBao(), RecordedOdoo("19")
    app = create_app(
        transport=httpx.MockTransport(bao), systems=httpx.MockTransport(system)
    )

    def talk(work, key=KEY):
        async def main():
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app),
                    base_url="http://gateway",
                    headers={"Authorization": f"Bearer {key}"} if key else {},
                ) as c:
                    return await work(c, app.state.connections)

        return asyncio.run(main())

    return bao, system, talk


def connect(bao, name="erp", **rules):
    access = {"kind": "odoo", "endpoint": "https://erp.example.org"}
    access |= {"database": "nt19", "user": "", "api_key": "READER", "ca": ""}
    bao.kv.setdefault(f"nettrades-connections/{name}/access", []).append(access)
    rules = {"enabled": True, "capabilities": ["crm.leads.search"]} | rules
    bao.kv.setdefault(f"nettrades-connections/{name}/rules", []).append(rules)


QUESTION = {
    "capability": "crm.leads.search",
    "arguments": RECORDED["19"]["calls"][0][1],
}


def test_only_the_coordinator_and_only_what_is_switched_on(world, caplog):
    bao, system, talk = world
    connect(bao)
    connect(bao, "off", enabled=False)
    connect(bao, "yes", enabled="yes")

    async def refused(c, _):
        assert (await c.get("/health")).status_code == 200
        for method, path in (
            ("GET", "/v1/capabilities"),
            ("POST", "/v1/connections/erp/call"),
            ("POST", "/v1/connections/erp/test"),
        ):
            r = await c.request(method, path, json=QUESTION)
            assert r.status_code == 401
        assert (await c.get("/docs")).status_code == 404

    talk(refused, key=None)
    talk(refused, key="K" * 64)
    assert not system.asked

    async def main(c, _):
        r = await c.post("/v1/connections/erp/call", json=QUESTION)
        assert (r.status_code, r.json()) == (200, RECORDED["19"]["calls"][0][2])
        for name, body, status, kind in (
            ("erp", {"capability": "contacts.search"}, 403, "not_allowed"),
            ("off", QUESTION, 403, "not_allowed"),
            ("yes", QUESTION, 403, "not_allowed"),
            ("nobody", QUESTION, 404, "not_connected"),
            ("..%2Fx", QUESTION, 404, None),
            ("ERP", QUESTION, 404, "not_connected"),
            ("erp", QUESTION | {"model": "res.users"}, 422, "invalid"),
            ("erp", [1], 422, "invalid"),
            ("erp", {"capability": "x" * 70_000}, 422, "invalid"),
        ):
            r = await c.post(f"/v1/connections/{name}/call", json=body)
            assert r.status_code == status, (name, r.text)
            assert kind is None or r.json()["error"]["kind"] == kind
        found = (await c.get("/v1/capabilities")).json()
        assert found["kinds"] == sorted(ADAPTERS)
        assert set(found["capabilities"]) == set(CAPABILITIES) | set(CHANGES)

    with caplog.at_level(logging.INFO):
        talk(main)
    said = " ".join(r.getMessage() for r in caplog.records if r.name != "httpx")
    assert "'erp' crm.leads.search: ok in" in said
    assert "office" not in said and "READER" not in said


def test_a_test_needs_no_rules(world):
    bao, _, talk = world
    connect(bao, enabled=False, capabilities=[])

    async def main(c, _):
        r = await c.post("/v1/connections/erp/test")
        tested = RECORDED["19"]["test"]
        assert r.json() == tested | {
            "capabilities": tested["capabilities"] | {name: "" for name in CHANGES}
        }

    talk(main)


def test_new_rules_and_a_new_credential(world):
    bao, system, talk = world
    connect(bao)

    async def main(c, connections):
        now = [100.0]
        connections._clock = lambda: now[0]

        def ask():
            return c.post("/v1/connections/erp/call", json=QUESTION)

        assert (await ask()).status_code == 200
        connect(bao, enabled=False)
        now[0] += 21
        assert (await ask()).status_code == 403
        connect(bao)
        bao.kv["nettrades-connections/erp/access"][-1]["api_key"] = "WRONG"
        now[0] += 21
        r = await ask()
        assert r.json()["error"]["kind"] == "refused" and system.asked[-1]["key"] == (
            "WRONG"
        )
        bao.kv.clear()
        now[0] += 21
        assert (await ask()).status_code == 404
        assert not connections._open

    talk(main)


def test_without_openbao_or_a_key_it_says_so(world, tmp_path):
    bao, _, talk = world
    bao.down = True

    async def main(c, _):
        assert (await c.get("/health")).status_code == 200
        r = await c.post("/v1/connections/erp/call", json=QUESTION)
        assert (r.status_code, r.json()["error"]["kind"]) == (503, "unavailable")
        (tmp_path / "key").write_text("")
        r = await c.get("/v1/capabilities")
        assert (r.status_code, r.json()["error"]["kind"]) == (503, "unavailable")

    talk(main)


def test_the_error_model():
    assert all(400 <= status < 600 for status in KINDS.values())
    e = ConnectorError("busy", "wait", retry_after=9)
    assert e.body() == {"error": {"kind": "busy", "message": "wait", "retry_after": 9}}


def test_vendors_are_named_in_their_adapter_only():
    """ADR-043 decision 4."""
    folder = ROOT / "nettrades-connectors"
    for f in (folder / "gateway").glob("*.py"):
        text = f.read_text(encoding="utf-8").lower()
        assert not re.search("odoo|salesforce|sap|searxng|brave", text), f.name
    assert {f.stem for f in (folder / "adapters").glob("*.py")} == {
        "__init__",
        *(set(ADAPTERS) - {"postgresql", "web-searxng", "web-brave"}),
        *OWN,
        "sql",
        "web_search",
    }
    assert ADAPTERS["postgresql"].__module__ == "adapters.sql"
    for kind in ("web-searxng", "web-brave"):
        assert ADAPTERS[kind].__module__ == "adapters.web_search"
    assert not set(ADAPTERS) & set(OWN)
