"""#621: a record of changes that shows when it was changed.

- every change gets into the chain, once, also with several replicas;
- what is changed, removed or added in the database is found by its name, and
  so is a chain that was written anew or that is older than its checkpoints;
- an administrator explains a finding, and the reason is part of the record;
- months that are dropped by their rule leave a chain that can be checked;
- an export can be checked with scripts/check-audit-export.py alone."""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import hashlib
import json
import subprocess
import sys

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg_pool import AsyncConnectionPool

import audit
import audit_chain as chain
import retention
import tenancy
import test_application_keys as keys
from conftest import REPO
from test_application_keys import SERVICE, bearer, execute, new_key, rows, run, sign_in

base_coordinator = keys.coordinator
base_infra = keys.infra
CHECKER = REPO / "scripts" / "check-audit-export.py"


class Bao:
    """OpenBao with what the policy of init-openbao.sh allows. The real one is
    asked in test_openbao_init.py."""

    def __init__(self, tmp_path):
        self.key = Ed25519PrivateKey.generate()
        self.kept: dict[str, dict] = {}
        self.away = False
        token = tmp_path / "token"
        token.write_text("t")
        self.vault = chain.Vault(
            "http://bao", token, transport=httpx.MockTransport(self.answer)
        )

    def answer(self, request: httpx.Request) -> httpx.Response:
        if self.away:
            raise httpx.ConnectError("away")
        path = request.url.path.removeprefix("/v1/")
        name = path.rpartition("/")[2]
        if path == "transit/sign/nettrades-audit":
            text = base64.b64decode(json.loads(request.content)["input"])
            value = base64.b64encode(self.key.sign(text)).decode()
            return self.data({"signature": f"vault:v1:{value}"})
        if path == "transit/keys/nettrades-audit":
            public = self.key.public_key().public_bytes_raw()
            return self.data(
                {"keys": {"1": {"public_key": base64.b64encode(public).decode()}}}
            )
        if request.method == "LIST":
            kept = {"keys": list(self.kept)}
            return self.data(kept) if self.kept else httpx.Response(404, json={})
        assert path.startswith("secret/data/nettrades-audit/")
        if request.method == "GET":
            if name in self.kept:
                return self.data({"data": self.kept[name]})
            return httpx.Response(404, json={})
        if name in self.kept:
            return httpx.Response(403, json={"errors": ["permission denied"]})
        self.kept[name] = json.loads(request.content)["data"]
        return self.data({"version": 1})

    @staticmethod
    def data(value):
        return httpx.Response(200, json={"data": value})


@pytest.fixture
def infra(base_infra):
    run(base_infra, lambda p: tenancy.ensure_tenant(p, changed_by="test"))
    return base_infra


@pytest.fixture
def bao(tmp_path):
    made = Bao(tmp_path)
    chain.configure(made.vault)
    yield made
    chain.configure(None)


def jobs_changed(dsn, first, last, at="2026-12-01 12:00Z"):
    """Changes with a time that is given, in one part of the platform."""
    execute(
        dsn,
        "INSERT INTO nettrades_job_change (name, detail, changed_by, changed_at)"
        " SELECT 'job' || i, jsonb_build_object('every', i, 'ä', 1.50), 'ada',"
        f" '{at}'::timestamptz + i * interval '1 second'"
        " FROM generate_series(%s::int, %s::int) i",
        first,
        last,
    )


def signed_at(dsn, bao, hour):
    now = dt.datetime(2026, 12, 2, hour, tzinfo=dt.timezone.utc)
    run(dsn, lambda p: chain.checkpoint(p, bao.vault, now=now))


def findings(dsn):
    found = run(dsn, chain.check)["check"]["findings"]
    return sorted((f["what"], f["name"]) for f in found)


def exported(dsn, tmp_path, **kw):
    """The file, and what the checker says of it."""
    asked = {
        "since": dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
        "until": dt.datetime(2099, 1, 1, tzinfo=dt.timezone.utc),
        "domain": None,
        "about": None,
        "made_by": "ada",
    } | kw

    async def go(pool):
        return b"".join([part async for part in await chain.export(pool, **asked)])

    text = run(dsn, go)
    return text, checked(tmp_path, text)


def checked(tmp_path, text, *more):
    file = tmp_path / "export.jsonl"
    file.write_bytes(text)
    r = subprocess.run(
        [sys.executable, "-I", CHECKER, file, *more], capture_output=True, text=True
    )
    return r.returncode, r.stdout + r.stderr


# -----------------------------------------------------------------------------
# Into the chain
# -----------------------------------------------------------------------------
def test_every_change_waits_and_gets_in_once(infra):
    tables = {
        name
        for (name,) in rows(
            infra,
            "SELECT tgrelid::regclass::text FROM pg_trigger"
            " WHERE tgname = 'nettrades_audit_waits' AND tgparentid = 0",
        )
    }
    ((view,),) = rows(infra, "SELECT pg_get_viewdef('nettrades_audit'::regclass)")
    assert len(tables) == len(audit.DOMAINS)
    assert all(f"FROM {t}" in view for t in tables)

    ((before,),) = rows(infra, "SELECT count(*) FROM nettrades_audit")
    jobs_changed(infra, 1, 2500)

    async def two_replicas():
        async with AsyncConnectionPool(infra, min_size=1) as a:
            async with AsyncConnectionPool(infra, min_size=1) as b:
                await asyncio.gather(*(chain.extend(p) for p in (a, b, a, b)))

    asyncio.run(two_replicas())
    assert rows(infra, "SELECT count(*) FROM nettrades_audit_waiting") == [(0,)]
    ((blocks, records, most),) = rows(
        infra,
        "SELECT count(*), sum(records), max(records) FROM nettrades_audit_block",
    )
    assert (records, most) == (before + 2500, chain.BLOCK)
    assert findings(infra) == []
    # Nothing new: no new block.
    run(infra, chain.extend)
    assert rows(infra, "SELECT count(*) FROM nettrades_audit_block") == [(blocks,)]


def test_a_change_that_is_undone_leaves_nothing(infra):
    import psycopg

    run(infra, chain.extend)
    with psycopg.connect(infra) as conn:
        conn.execute(
            "INSERT INTO nettrades_job_change (name, detail, changed_by)"
            " VALUES ('a', '{}', 'ada')"
        )
        conn.rollback()
    assert rows(infra, "SELECT count(*) FROM nettrades_audit_waiting") == [(0,)]


def test_what_a_checksum_is_made_of_stays(infra):
    """The chains that are there already must go on being right. A change here
    needs a second way beside this one, never another result."""
    row = {
        "domain": "setting",
        "id": 7,
        "action": "change",
        "target": "köln",
        "detail": {"previous": None, "now": [1, 2.5, True]},
        "changed_by": "ada",
        "changed_at": dt.datetime.fromisoformat("2026-12-01T13:00:00+01:00"),
    }
    text = (
        '{"action":"change","changed_at":"2026-12-01T12:00:00.000000+00:00",'
        '"changed_by":"ada","detail":{"now":[1,2.5,true],"previous":null},'
        '"domain":"setting","id":7,"target":"köln"}'
    )
    value = chain.record_sum(row)
    assert value == hashlib.sha256(text.encode()).digest()
    digest = chain.digest_of([7], value)
    assert digest == hashlib.sha256((7).to_bytes(8, "big") + value).digest()
    block = {
        "number": 1,
        "domain": "setting",
        "month": dt.date(2026, 12, 1),
        "records": 1,
        "made_at": row["changed_at"],
        "digest": digest,
    }
    text = (
        f'{{"digest":"{digest.hex()}","domain":"setting",'
        '"made_at":"2026-12-01T12:00:00.000000+00:00","month":"2026-12-01",'
        '"number":1,"records":1}'
    )
    total = hashlib.sha256(bytes(32) + text.encode()).digest()
    assert chain.block_sum(chain.START, block) == total


# -----------------------------------------------------------------------------
# What a check finds
# -----------------------------------------------------------------------------
def ids(dsn, name):
    ((one,),) = rows(dsn, "SELECT id FROM nettrades_job_change WHERE name = %s", name)
    return one


def test_a_changed_a_removed_and_an_added_record_are_named(infra, bao):
    jobs_changed(infra, 1, 20)
    assert findings(infra) == []
    five, six = ids(infra, "job5"), ids(infra, "job6")
    execute(
        infra,
        "UPDATE nettrades_job_change SET changed_by = 'bob' WHERE id = %s",
        five,
    )
    execute(infra, "DELETE FROM nettrades_job_change WHERE id = %s", six)
    # Past the trigger, as somebody would who has the database.
    execute(
        infra,
        "ALTER TABLE nettrades_job_change DISABLE TRIGGER nettrades_audit_waits;"
        "INSERT INTO nettrades_job_change (id, name, detail, changed_by)"
        " VALUES (9000, 'quiet', '{}', 'eve');"
        "ALTER TABLE nettrades_job_change ENABLE TRIGGER nettrades_audit_waits",
    )
    wrong = sorted(
        [("changed", f"job/{five}"), ("removed", f"job/{six}"), ("added", "job/9000")]
    )
    assert findings(infra) == wrong
    told = "SELECT kind, severity, title FROM nettrades_notification"
    told += " WHERE title LIKE 'The record of changes%%'"
    ((kind, severity, _),) = rows(infra, told)
    assert (kind, severity) == ("security", "critical")
    # It says so every time, but tells people once.
    assert findings(infra) == wrong
    assert len(rows(infra, told)) == 1


def test_a_record_that_is_gone_before_it_got_in_is_named(infra):
    jobs_changed(infra, 1, 3)
    gone = ids(infra, "job2")
    execute(infra, "DELETE FROM nettrades_job_change WHERE id = %s", gone)
    assert findings(infra) == [("removed", f"job/{gone}")]
    jobs_changed(infra, 4, 6)  # and the chain goes on
    run(infra, chain.extend)
    assert rows(infra, "SELECT id FROM nettrades_audit_waiting") == [(gone,)]


def test_many_that_are_gone_do_not_stop_the_chain(infra, monkeypatch):
    monkeypatch.setattr(chain, "PORTION", 5)
    jobs_changed(infra, 1, 12)
    execute(infra, "DELETE FROM nettrades_job_change WHERE name <> 'job12'")
    run(infra, chain.extend)
    assert len(findings(infra)) == 11


def test_a_changed_and_a_removed_block_are_named(infra):
    for n in range(4):
        jobs_changed(infra, n, n)
        run(infra, chain.extend)
    ((last,),) = rows(infra, "SELECT max(number) FROM nettrades_audit_block")
    execute(
        infra,
        "UPDATE nettrades_audit_block SET records = 2 WHERE number = %s",
        last - 1,
    )
    assert findings(infra) == [("block_changed", str(last - 1))]
    execute(infra, "DELETE FROM nettrades_audit_block WHERE number = %s", last - 1)
    gone = findings(infra)
    assert ("blocks_missing", f"{last - 1}-{last - 1}") in gone
    assert any(what == "added" for what, _ in gone)


def write_anew(dsn):
    """What somebody with the whole database can do: change a record and make
    all checksums again."""
    execute(
        dsn,
        "UPDATE nettrades_job_change SET changed_by = 'bob' WHERE name = 'job1';"
        "DELETE FROM nettrades_audit_block;"
        "INSERT INTO nettrades_audit_waiting (domain, id)"
        " SELECT domain, id FROM nettrades_audit ON CONFLICT DO NOTHING",
    )
    run(dsn, chain.extend)


def test_a_chain_that_was_written_anew_does_not_fit_its_checkpoints(infra, bao):
    jobs_changed(infra, 1, 5)
    run(infra, chain.extend)
    signed_at(infra, bao, 9)
    signed_at(infra, bao, 9)  # once an hour
    signed_at(infra, bao, 10)  # nothing new
    assert list(bao.kept) == ["2026-12-02T09Z"]
    assert findings(infra) == []
    write_anew(infra)
    assert findings(infra) == [("checkpoint", "2026-12-02T09Z")]


def test_a_quiet_time_before_it_was_written_anew_does_not_help(infra, bao):
    """The checkpoint is old, not the first of its month, and there is a newer
    one that fits the new chain."""
    jobs_changed(infra, 1, 5)
    run(infra, chain.extend)
    for day, hour in ((1, 8), (3, 9), (3, 10)):
        jobs_changed(infra, day * 100 + hour, day * 100 + hour)
        run(infra, chain.extend)
        now = dt.datetime(2025, 3, day, hour, tzinfo=dt.timezone.utc)
        run(infra, lambda p: chain.checkpoint(p, bao.vault, now=now))
    run(infra, chain.check)
    ((_, _, looked),) = rows(
        infra, "SELECT blocks, records, checkpoints FROM nettrades_audit_check"
    )
    assert looked == 1  # the last of the month stands for the others
    write_anew(infra)
    signed_at(infra, bao, 11)
    assert findings(infra) == [("checkpoint", "2025-03-03T10Z")]


def test_a_checkpoint_with_another_signature_is_named(infra, bao):
    jobs_changed(infra, 1, 5)
    run(infra, chain.extend)
    signed_at(infra, bao, 9)
    bao.kept["2026-12-02T09Z"]["number"] = 1
    assert findings(infra) == [("checkpoint_unsigned", "2026-12-02T09Z")]


def test_an_older_state_is_found_and_explained(infra, bao, tmp_path):
    """A backup was restored: the chain is shorter than its checkpoints say."""
    jobs_changed(infra, 1, 5)
    run(infra, chain.extend)
    ((kept,),) = rows(infra, "SELECT max(number) FROM nettrades_audit_block")
    jobs_changed(infra, 6, 9)
    run(infra, chain.extend)
    signed_at(infra, bao, 9)
    execute(infra, "DELETE FROM nettrades_audit_block WHERE number > %s", kept)
    execute(
        infra,
        "DELETE FROM nettrades_job_change WHERE name IN ('job6','job7','job8','job9')",
    )
    assert findings(infra) == [("checkpoint", "2026-12-02T09Z")]
    code, said = exported(infra, tmp_path)[1]
    assert code == 1 and "isn't what it was on 2026-12-02T09" in said

    with pytest.raises(chain.Invalid):
        run(infra, lambda p: chain.explain(p, " no ", changed_by="ada"))
    why = "the backup of 1 December was restored"
    state = run(infra, lambda p: chain.explain(p, why, changed_by="ada"))
    assert state["check"]["findings"] == []
    with pytest.raises(chain.Invalid):
        run(infra, lambda p: chain.explain(p, why, changed_by="ada"))
    assert findings(infra) == []  # also when it is checked again
    assert ("explain", "ada") in rows(
        infra, "SELECT action, changed_by FROM nettrades_audit WHERE domain = 'audit'"
    )
    code, said = exported(infra, tmp_path)[1]
    assert code == 0 and why in said
    # Only what was explained: something new is reported.
    signed_at(infra, bao, 11)
    write_anew(infra)
    assert findings(infra) == [("checkpoint", "2026-12-02T11Z")]


def test_without_openbao_the_chain_goes_on_and_the_job_says_it(infra, bao):
    import jobs

    jobs_changed(infra, 1, 5)
    bao.away = True
    with pytest.raises(jobs.JobFailed, match="can't be reached"):
        run(infra, lambda p: chain._chain(jobs.Work(p, 1, 1, {})))
    assert rows(infra, "SELECT count(*) FROM nettrades_audit_waiting") == [(0,)]
    with pytest.raises(jobs.JobFailed, match="can't be reached"):
        run(infra, lambda p: chain._check_daily(jobs.Work(p, 1, 1, {})))
    assert rows(infra, "SELECT count(*) FROM nettrades_audit_check") == [(0,)]


# -----------------------------------------------------------------------------
# Months that are dropped
# -----------------------------------------------------------------------------
def test_dropped_months_leave_a_chain_that_can_be_checked(infra, bao, tmp_path):
    table = "nettrades_file_change"
    ((months,),) = rows(
        infra,
        "SELECT count(*) FROM pg_inherits WHERE inhparent = %s::regclass",
        table,
    )
    assert months
    execute(
        infra,
        "CREATE TABLE nettrades_file_change_p2020_01 PARTITION OF nettrades_file_change"
        " FOR VALUES FROM ('2020-01-01 00:00Z') TO ('2020-02-01 00:00Z')",
    )
    execute(
        infra,
        "INSERT INTO nettrades_file_change (workspace_id, action, file_id,"
        "  changed_by, changed_at)"
        " VALUES ('w', 'delete', 'fil_1', 'ada', '2020-01-10 00:00Z'),"
        "        ('w', 'delete', 'fil_2', 'ada', now())",
    )
    dropped = run(infra, lambda p: retention.keep_months(p, table))
    assert dropped == ["nettrades_file_change_p2020_01"]
    assert findings(infra) == []
    ((detail,),) = rows(
        infra, "SELECT detail FROM nettrades_audit_change WHERE action = 'drop_months'"
    )
    assert detail == {"months": ["2020-01-01"]}
    code, said = exported(infra, tmp_path)[1]
    assert code == 0, said
    # Somebody else who empties a block isn't believed.
    execute(
        infra,
        "UPDATE nettrades_audit_block SET ids = NULL, sums = NULL"
        " WHERE domain = 'file' AND month > '2021-01-01'",
    )
    assert [what for what, _ in findings(infra)] == ["added", "month_removed"]


# -----------------------------------------------------------------------------
# Handing it over
# -----------------------------------------------------------------------------
def test_an_export_is_checked_without_the_coordinator(infra, bao, tmp_path):
    jobs_changed(infra, 1, 1200)
    jobs_changed(infra, 5000, 5002, at="2026-10-01 12:00Z")
    run(infra, chain.extend)
    signed_at(infra, bao, 9)
    text, (code, said) = exported(infra, tmp_path)
    assert code == 0, said
    assert "Checkpoints:   1," in said and "Not in here:   0 " in said
    key = next(line.split()[-1] for line in said.splitlines() if "Key:" in line)
    assert checked(tmp_path, text, "--fingerprint", key)[0] == 0
    assert checked(tmp_path, text, "--fingerprint", "ab")[0] == 1

    lines = text.splitlines(keepends=True)
    record = next(i for i, one in enumerate(lines) if b'"target":"job7"' in one)
    ids_of = next(i for i, one in enumerate(lines) if b'"ids"' in one)
    for changed, why in (
        (lines[record].replace(b'"ada"', b'"bob"'), "was changed"),
        (b"", "changed after it was signed"),
    ):
        wrong = b"".join(lines[:record] + [changed] + lines[record + 1 :])
        code, said = checked(tmp_path, wrong)
        assert code == 1 and why in said, said
    code, said = checked(tmp_path, b"".join(lines[:-1]))
    assert code == 1 and "the end of the file is missing" in said
    code, said = checked(tmp_path, b"".join(lines[:ids_of] + lines[ids_of + 1 :]))
    assert code == 1
    assert checked(tmp_path, b"{}\n")[0] == checked(tmp_path, b"")[0] == 2
    # Signed again with another key, everything fits but the fingerprint.
    assert checked(tmp_path, text.replace(b'"tenant":"', b'"tenant":"x'))[0] == 1


def test_an_export_of_a_part_says_how_much_is_left_out(infra, bao, tmp_path):
    jobs_changed(infra, 1, 30)
    jobs_changed(infra, 100, 104, at="2026-10-01 12:00Z")

    def day(month, n):
        return dt.datetime(2026, month, n, tzinfo=dt.timezone.utc)

    _, (code, said) = exported(infra, tmp_path, domain="job", about="job7")
    assert code == 0 and "Records:       1\n" in said and "Not in here:   34 " in said
    for about, n in (("ada", 35), ("bob", 0)):
        _, (code, said) = exported(infra, tmp_path, domain="job", about=about)
        assert code == 0 and f"Records:       {n}\n" in said
    text, (code, said) = exported(
        infra, tmp_path, since=day(10, 1), until=day(10, 2), domain="job"
    )
    assert code == 0 and "Records:       5\n" in said, said
    assert b'"job100"' in text and b'"job7"' not in text
    gone = ids(infra, "job9")
    execute(infra, "DELETE FROM nettrades_job_change WHERE id = %s", gone)
    _, (code, said) = exported(infra, tmp_path, about="job7")
    assert code == 1 and f"the record job/{gone} was removed" in said
    with pytest.raises(chain.Invalid):
        exported(infra, tmp_path, since=day(2, 1), until=day(1, 1))


# -----------------------------------------------------------------------------
# The API
# -----------------------------------------------------------------------------
def test_who_may_check_explain_and_export(base_coordinator, bao, tmp_path, monkeypatch):
    client, dsn = base_coordinator
    chain.configure(bao.vault)  # the start of the service has set up its own
    ada, ada_id = sign_in(client, dsn, "ada", "admin")
    aud, _ = sign_in(client, dsn, "aud", "auditor")
    mia, _ = sign_in(client, dsn, "mia", "member")
    oz, _ = sign_in(client, dsn, "oz", "operator")
    period = {"since": "2026-01-01T00:00:00Z", "until": "2099-01-01T00:00:00Z"}
    for who in (mia, oz, bearer(new_key(client, mia)["key"])):
        assert client.get("/audit/check", headers=who).status_code == 403
        assert client.post("/audit/check", headers=who).status_code == 403
        r = client.get("/audit/export", headers=who, params=period)
        assert r.status_code == 403
    r = client.post("/audit/explain", headers=aud, json={"reason": "a reason"})
    assert r.status_code == 403

    assert client.get("/audit/check", headers=aud).json()["may_explain"] is False
    assert client.get("/audit/check", headers=ada).json()["may_explain"] is True
    r = client.post("/audit/check", headers=aud)
    assert r.status_code == 202 and "checkpoints_on" in r.json(), r.text
    run(dsn, chain.check)
    found = client.get("/audit/check", headers=SERVICE).json()
    assert found["check"]["findings"] == [] and found["check"]["records"] > 0
    r = client.post("/audit/explain", headers=ada, json={"reason": "a reason"})
    assert r.status_code == 422 and "nothing to explain" in r.text

    r = client.get("/audit/export", headers=aud, params=period)
    assert r.status_code == 200, r.text
    assert ".jsonl" in r.headers["content-disposition"]
    assert checked(tmp_path, r.content)[0] == 0
    last = client.get("/audit?domain=audit&limit=1", headers=ada).json()["changes"][0]
    assert last["action"] == "export" and last["changed_by"] != ada_id

    for wrong in ({"since": "2026-01-01T00:00:00"}, {"domain": "x"}, {"about": ""}):
        r = client.get("/audit/export", headers=aud, params=period | wrong)
        assert r.status_code == 422, wrong
    turned = {"since": period["until"], "until": period["since"]}
    r = client.get("/audit/export", headers=aud, params=turned)
    assert r.status_code == 422
    bao.away = True
    r = client.get("/audit/export", headers=aud, params=period)
    assert r.status_code == 503 and "can't be reached" in r.json()["detail"]
    chain.configure(None)
    r = client.get("/audit/export", headers=aud, params=period)
    assert r.status_code == 503 and "isn't set up" in r.json()["detail"]
