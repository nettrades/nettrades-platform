"""#272: the screens for API keys.

Covered here, against the real app and a real database:
  - the list in pages, the newest first; keys that ended are apart, whether
    they were revoked or their time was over;
  - finding a key by a word of its name, by its last four characters and by its
    owner, and never one that the caller may not see;
  - how long a key can last, and whether people can make them for themselves,
    as the administrator set it;
  - before a key ends its owner is told, once; for a machine's key the
    administrators are.
"""

from __future__ import annotations

import datetime as dt

import pytest

import application_keys as ak
import jobs
import notifications
import settings
import test_application_keys as keys
from test_application_keys import (
    SERVICE,
    execute,
    infra,
    make_key,
    new_key,
    rows,
    run,
    setup_people,
    sign_in,
)

coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture

URL = "/application-keys"


def ask(client, headers, **params):
    r = client.get(URL, headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def names(answer):
    return [k["name"] for k in answer["keys"]]


def give(dsn, key, value):
    run(dsn, lambda p: settings.change(p, key, value, changed_by="test"))


def let_it_end(dsn, key_id, ended="1 second"):
    execute(
        dsn,
        "UPDATE nettrades_application_key SET created_at = now() - interval '9 days',"
        " expires_at = now() - %s::interval WHERE key_id = %s",
        ended,
        key_id,
    )


# -----------------------------------------------------------------------------
# The list
# -----------------------------------------------------------------------------
def test_pages_and_the_keys_that_ended(coordinator, monkeypatch):
    monkeypatch.setenv("NETTRADES_WEB_URL", "https://ai.example.org/")
    client, dsn = coordinator
    mia, who = sign_in(client, dsn, "mia", "member")
    ada, _ = sign_in(client, dsn, "ada", "admin")
    made = {n: new_key(client, mia, name=n) for n in ("one", "two", "three", "four")}
    new_key(client, ada, name="hers")

    page = ask(client, mia, limit=3)
    assert names(page) == ["four", "three", "two"]
    assert page["base_url"] == "https://ai.example.org/api/v1"
    assert page["may_make"] and not page["administers"] and page["max_days"] == 365
    first = page["keys"][0]
    assert (first["owner_name"], first["owner_kind"]) == ("mia", "user")
    assert first["workspace_name"] == "Default" and first["in_use"]
    rest = ask(client, mia, limit=3, after=page["next"])
    assert names(rest) == ["one"] and rest["next"] is None

    client.post(
        f"{URL}/{made['two']['key_id']}/revoke", headers=ada, json={"reason": "old"}
    )
    let_it_end(dsn, made["one"]["key_id"])
    assert names(ask(client, mia)) == ["four", "three"]
    ended = ask(client, mia, ended=True)
    assert names(ended) == ["two", "one"]
    assert [k["revoked_by_name"] for k in ended["keys"]] == ["ada", None]
    assert not any(k["in_use"] for k in ended["keys"])
    page = ask(client, mia, ended=True, limit=1)
    assert names(ask(client, mia, ended=True, after=page["next"])) == ["one"]
    assert names(ask(client, ada, mine=True)) == ["hers"]
    assert names(ask(client, ada, principal_id=who)) == ["four", "three"]
    assert client.get(URL, headers=ada, params={"after": "1"}).status_code == 422
    assert client.get(URL, headers=SERVICE, params={"mine": True}).status_code == 422


def test_finding_a_key(coordinator, monkeypatch):
    client, dsn = coordinator
    mia, _ = sign_in(client, dsn, "mia", "member")
    ada, _ = sign_in(client, dsn, "ada", "admin")
    bot = client.post(
        "/identity/service-accounts", headers=ada, json={"name": "Night Watch"}
    ).json()["principal_id"]
    editor = new_key(client, mia, name="Editor on the laptop")
    report = new_key(client, ada, name="Weekly report")
    new_key(client, ada, name="Cameras", principal_id=bot)

    assert names(ask(client, ada, q="LAP")) == ["Editor on the laptop"]
    assert names(ask(client, ada, q="week rep")) == ["Weekly report"]
    assert names(ask(client, ada, q="watch")) == ["Cameras"]  # by its owner
    assert names(ask(client, ada, q="mia")) == ["Editor on the laptop"]
    assert names(ask(client, ada, q=f" {report['last4']} ")) == ["Weekly report"]
    assert names(ask(client, ada, q="zzz")) == []
    assert names(ask(client, ada, q="lap", ended=True)) == []
    # Nobody learns of a key that isn't theirs, whatever they search for.
    for q in ("week", "watch", "ada", report["last4"]):
        assert names(ask(client, mia, q=q)) == []
    client.post(f"{URL}/{editor['key_id']}/revoke", headers=mia)
    assert names(ask(client, mia, q="lap")) == []
    assert names(ask(client, mia, q="lap", ended=True)) == ["Editor on the laptop"]
    # A search that fits more than it looks at says so.
    assert not ask(client, ada, q="week")["many"]
    monkeypatch.setattr(ak, "MANY", 1)
    assert ask(client, ada, q="week")["many"] and not ask(client, ada)["many"]
    # Signs that mean something to PostgreSQL are only text here.
    for q in ("%", "'", "a & | !", ":*", "\\", "____", "x" * 200):
        ask(client, ada, q=q)


# -----------------------------------------------------------------------------
# What the administrator decides
# -----------------------------------------------------------------------------
def test_how_long_a_key_can_last(infra):
    who = setup_people(infra)["user"]

    def days(**kw):
        _, key = make_key(infra, who, **kw)
        return key["expires_at"] and (key["expires_at"] - key["created_at"]).days

    assert (days(), days(expires_in_days=30)) == (365, 30)
    give(infra, "keys.max_days", 60)
    assert (days(), days(expires_in_days=60)) == (60, 60)
    with pytest.raises(ak.Invalid, match="60 days at most"):
        days(expires_in_days=61)
    give(infra, "keys.max_days", 0)
    assert (days(), days(expires_in_days=3650)) == (None, 3650)


def test_whether_people_make_their_own(coordinator):
    client, dsn = coordinator
    mia, _ = sign_in(client, dsn, "mia", "member")
    ada, _ = sign_in(client, dsn, "ada", "admin")
    new_key(client, mia, name="before")
    give(dsn, "keys.people_may_make", 0)
    r = client.post(URL, headers=mia, json={"name": "x", "scopes": ["agents"]})
    assert r.status_code == 403 and "administrators" in r.json()["detail"]
    page = ask(client, mia)
    assert not page["may_make"] and names(page) == ["before"]
    new_key(client, ada, name="hers")
    assert ask(client, ada)["may_make"]


# -----------------------------------------------------------------------------
# Before a key ends
# -----------------------------------------------------------------------------
def test_the_owner_is_told_once_before_a_key_ends(infra):
    p = setup_people(infra)
    in_days = {}
    for name, whose, lasts, left in (
        ("long gone", "user", 90, -1),
        ("soon", "user", 90, 13),
        ("later", "user", 90, 15),
        ("a week, new", "user", 7, 6),
        ("a week, ending", "user", 7, 1),
        ("revoked", "user", 90, 5),
        ("machine", "robot", 90, 3),
    ):
        _, key = make_key(infra, p[whose], name=name, expires_in_days=lasts)
        execute(
            infra,
            "UPDATE nettrades_application_key SET"
            " created_at = now() - make_interval(days => %s),"
            " expires_at = now() + make_interval(days => %s) WHERE key_id = %s",
            lasts - left,
            left,
            key["key_id"],
        )
        in_days[name] = key["key_id"]
    run(infra, lambda pool: ak.revoke(pool, in_days["revoked"], changed_by="test"))

    for _ in range(2):
        run(infra, lambda pool: ak._warn(jobs.Work(pool, 1, 1)))
    told = rows(
        infra,
        "SELECT title, principal_id, roles, link FROM nettrades_notification"
        " WHERE kind = 'key_ending' ORDER BY title",
    )
    assert [(t.split("”")[0][13:], *rest) for t, *rest in told] == [
        ("a week, ending", p["user"], None, "/keys"),
        ("machine", None, ["admin", "owner"], "/admin"),
        ("soon", p["user"], None, "/keys"),
    ]
    end = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=13)
    assert "of Nightly job ends on" in told[1][0]
    assert f"{end:%B %Y}" in told[2][0]
    # A person without a role for it doesn't hear of the machine's.
    mine = run(infra, lambda pool: notifications.list_for(pool, p["user"]))
    assert len(mine) == 2


def test_the_job_is_there():
    import app

    assert ak in app.JOB_MODULES and jobs._regular()["keys.ending"].every == 6 * 3600
