"""#277: settings in one place, and old event records deleted by the month.

Covered here, with a real database:
  - a setting: its default, a change with its record, the default again; a
    value that is out of bounds or of the wrong kind changes nothing;
  - changes at the same moment are recorded one after the other;
  - who may read and change them;
  - the event tables: a row goes into its month; one for a month that isn't
    there is stored all the same, and moved when the month is made; what is
    older than the setting is dropped, and nothing else;
  - the floor of 30 days, and that only the event tables can be dropped, also
    for the application's own role;
  - a table with rows from before the migration keeps them, with its
    row-level security;
  - when a setting can't be read, nothing is deleted.
"""

from __future__ import annotations

import asyncio
import datetime as dt

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

import db_roles
import jobs
import retention
import schema_migrate as sm
import settings
import test_application_keys as keys
from test_application_keys import SERVICE, execute, rows, sign_in

coordinator = keys.coordinator
DAYS = "retention.requests_days"


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, keys.INFRA, log=lambda *_: None)
    return dsn


def with_pool(dsn, fn):
    async def main():
        async with AsyncConnectionPool(dsn, min_size=1, max_size=8) as pool:
            return await fn(pool)

    return asyncio.run(asyncio.wait_for(main(), 60))


def change(dsn, key, value, by="ada"):
    return with_pool(dsn, lambda p: settings.change(p, key, value, changed_by=by))


def value(dsn, key=DAYS):
    return with_pool(dsn, lambda p: settings.value(p, key))


# -----------------------------------------------------------------------------
# Settings
# -----------------------------------------------------------------------------
def test_every_setting_is_within_its_own_limits():
    for key, setting in settings.SETTINGS.items():
        assert setting.key == key and setting.about and setting.group
        assert setting.check(setting.default) == setting.default


def test_a_change_its_record_and_the_default_again(infra):
    assert value(infra) == 365
    change(infra, DAYS, 180)
    assert value(infra) == 180
    change(infra, DAYS, 180, by="bob")  # nothing new: no record
    change(infra, DAYS, None, by="cy")
    assert value(infra) == 365
    assert rows(infra, "SELECT count(*) FROM nettrades_setting") == [(0,)]
    assert rows(
        infra,
        "SELECT action, target, detail, changed_by FROM nettrades_audit"
        " WHERE domain = 'setting' ORDER BY entry",
    ) == [
        ("change", DAYS, {"previous": 365, "now": 180}, "ada"),
        ("change", DAYS, {"previous": 180, "now": 365}, "cy"),
    ]


@pytest.mark.parametrize("wrong", [29, 3651, -1, "180", 180.5, True, [180], {}])
def test_a_wrong_value_changes_nothing(infra, wrong):
    change(infra, DAYS, 90)
    with pytest.raises(settings.Invalid):
        change(infra, DAYS, wrong)
    assert value(infra) == 90


def test_a_stored_value_that_is_no_longer_accepted_counts_as_none(infra, caplog):
    execute(
        infra,
        "INSERT INTO nettrades_setting (key, value, changed_by) VALUES (%s, '7', 'x')",
        DAYS,
    )
    assert value(infra) == 365
    assert "not used" in caplog.text


def test_changes_at_the_same_moment_have_the_value_before_them(infra):
    async def main(pool):
        await asyncio.gather(
            *(
                settings.change(pool, DAYS, n, changed_by=str(n))
                for n in range(100, 116)
            )
        )

    with_pool(infra, main)
    found = rows(
        infra, "SELECT previous, value FROM nettrades_setting_change ORDER BY id"
    )
    assert len(found) == 16
    assert [before for before, _ in found] == [365] + [now for _, now in found[:-1]]


def test_the_api(coordinator):
    client, dsn = coordinator
    admin, _ = sign_in(client, dsn, "ada", "admin")
    auditor, _ = sign_in(client, dsn, "aud", "auditor")
    member, _ = sign_in(client, dsn, "mia", "member")

    def one(answer):
        assert answer.status_code == 200, answer.text
        return next(s for s in answer.json()["settings"] if s["key"] == DAYS)

    path = f"/settings/{DAYS}"
    first = one(client.get("/settings", headers=auditor))
    assert (first["value"], first["default"], first["changed_by"]) == (365, 365, None)
    assert (first["minimum"], first["maximum"], first["unit"]) == (30, 3650, "days")

    changed = one(client.put(path, headers=admin, json={"value": 60}))
    assert changed["value"] == 60 and changed["changed_by_name"]
    for wrong in ({"value": 5}, {"value": "60"}, {}, {"value": 60, "key": "x"}):
        assert client.put(path, headers=admin, json=wrong).status_code == 422
    assert one(client.get("/settings", headers=SERVICE))["value"] == 60
    r = client.put("/settings/retention.other", headers=admin, json={"value": 60})
    assert r.status_code == 404
    assert one(client.put(path, headers=admin, json={"value": None}))["value"] == 365

    assert client.put(path, headers=auditor, json={"value": 60}).status_code == 403
    assert client.get("/settings", headers=member).status_code == 403
    assert client.get("/settings").status_code == 401


# -----------------------------------------------------------------------------
# The event tables
# -----------------------------------------------------------------------------
def request(dsn, days_ago, n=1):
    execute(
        dsn,
        "INSERT INTO nettrades_inference_request (request_id, route, data_class,"
        " stream, status, http_status, duration_ms, created_at)"
        " SELECT 'req_' || md5(random()::text), 'chat.completions', 'network',"
        " false, 'ok', 200, 1, now() - make_interval(days => %s)"
        " FROM generate_series(1, %s)",
        days_ago,
        n,
    )


def months(dsn, table="nettrades_inference_request"):
    return {
        name.removeprefix(table)
        for (name,) in rows(
            dsn,
            "SELECT c.relname::text FROM pg_inherits i JOIN pg_class c"
            " ON c.oid = i.inhrelid WHERE i.inhparent = %s::regclass",
            table,
        )
    }


def month(days_ago=0):
    day = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago)
    return day.strftime("_p%Y_%m")


def count(dsn, table="nettrades_inference_request"):
    return rows(dsn, f"SELECT count(*) FROM {table}")[0][0]


def keep(dsn, table="nettrades_inference_request"):
    return with_pool(dsn, lambda p: retention.keep_months(p, table))


@pytest.mark.parametrize("table", retention.BY_MONTH)
def test_this_month_and_the_next_three_are_there(infra, table):
    there = months(infra, table)
    assert "_other" in there and month() in there and len(there) == 5
    assert keep(infra, table) == []
    assert months(infra, table) == there


def test_old_months_are_dropped_and_younger_ones_kept(infra):
    request(infra, 0, 3)
    request(infra, 100, 5)
    request(infra, 200, 7)
    request(infra, 500, 11)
    # There was no such month: stored all the same.
    other = "nettrades_inference_request_other"
    assert count(infra) == 26 and count(infra, other) == 23

    # The default, a year: only what is older is gone.
    assert [m[-8:] for m in keep(infra)] == [month(500)[1:]]
    assert count(infra) == 15 and count(infra, other) == 0
    assert {month(), month(100), month(200)} <= months(infra)
    one = f"nettrades_inference_request{month(100)}"
    assert count(infra, one) == 5

    # A month goes when all of it is older, not before.
    change(infra, DAYS, 30)
    keep(infra)
    assert count(infra) == 3 and month(100) not in months(infra)
    assert month() in months(infra)


def test_what_is_younger_than_30_days_can_not_be_deleted(infra):
    request(infra, 29)
    with psycopg.connect(infra) as conn:
        for table, days in (
            ("nettrades_inference_request", 29),
            ("nettrades_inference_request", None),
            ("nettrades_principal", 400),
            ("nettrades_tenancy_change", 400),
            (None, 400),
        ):
            with pytest.raises(psycopg.errors.RaiseException):
                conn.execute("SELECT nettrades_keep_months(%s, %s)", (table, days))
            conn.rollback()
    assert count(infra) == 1


def test_when_the_setting_cannot_be_read_nothing_is_deleted(infra):
    request(infra, 500)
    execute(infra, "ALTER TABLE nettrades_setting RENAME TO away")
    with pytest.raises(psycopg.Error):
        keep(infra)
    assert count(infra) == 1


def test_the_applications_role_can_do_it_through_the_function_only(
    pg_database, tmp_path
):
    """As installed: the migrations run as nettrades_migrate, and the
    Coordinator connects as nettrades_app, which owns nothing."""
    infra, checkpoints = pg_database(), pg_database()
    quiet = {"log": lambda *_: None}
    db_roles.ensure_roles(infra, checkpoints, tmp_path / "password", **quiet)
    sm.migrate(infra, keys.INFRA, as_role=db_roles.MIGRATE_ROLE, **quiet)
    request(infra, 500)
    with psycopg.connect(infra) as conn:
        conn.execute("SET ROLE nettrades_app")
        conn.execute("INSERT INTO nettrades_signin_event (outcome) VALUES ('refused')")
        dropped = conn.execute(
            "SELECT nettrades_keep_months('nettrades_inference_request', 365)"
        ).fetchall()
        assert len(dropped) == 1
        conn.commit()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"DROP TABLE nettrades_inference_request{month()}")


def test_rows_from_before_the_migration_are_kept(pg_database, tmp_path):
    dsn = pg_database()
    before = tmp_path / "before"
    before.mkdir()
    for path in sorted(keys.INFRA.glob("*.sql")):
        if path.name < "0025":
            (before / path.name).write_text(path.read_text())
    sm.migrate(dsn, before, log=lambda *_: None)
    request(dsn, 0, 2)
    request(dsn, 90, 3)
    execute(dsn, "INSERT INTO nettrades_signin_event (outcome) VALUES ('refused')")
    execute(dsn, "INSERT INTO nettrades_egress_audit (destination) VALUES ('x')")
    ids = rows(dsn, "SELECT id FROM nettrades_inference_request ORDER BY id")
    policies = (
        "SELECT policyname::text, roles::text, cmd, qual, with_check FROM pg_policies"
        " WHERE tablename = 'nettrades_inference_request' ORDER BY 1"
    )
    as_before = rows(dsn, policies)
    assert len(as_before) == 2

    sm.migrate(dsn, keys.INFRA, log=lambda *_: None)
    assert rows(dsn, "SELECT id FROM nettrades_inference_request ORDER BY id") == ids
    assert rows(dsn, policies) == as_before
    assert rows(
        dsn,
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class"
        " WHERE relname = 'nettrades_inference_request'",
    ) == [(True, True)]
    assert month(90) in months(dsn)
    request(dsn, 0)  # the IDs go on
    assert rows(dsn, "SELECT max(id) FROM nettrades_inference_request") == [(6,)]
    assert count(dsn, "nettrades_signin_event") == 1
    assert count(dsn, "nettrades_egress_audit") == 1


def test_the_jobs_go_by_the_settings(infra):
    for name in ("events.keep_months", "jobs.prune", "notifications.prune"):
        assert jobs._jobs[name].every == 24 * 3600
    execute(
        infra,
        "INSERT INTO nettrades_job_run (job, state, finished_at) SELECT 'x.y',"
        " 'done', now() - make_interval(days => d) FROM unnest(ARRAY[5, 10, 40]) d",
    )
    request(infra, 500)

    def prune():
        async def main(pool):
            for name in ("events.keep_months", "jobs.prune", "notifications.prune"):
                await jobs._jobs[name].run(jobs.Work(pool, 1, 1, {}))

        with_pool(infra, main)
        return count(infra, "nettrades_job_run")

    assert prune() == 2
    assert count(infra) == 0
    change(infra, "retention.job_runs_days", 7)
    assert prune() == 1
