"""Deleting what the platform knows about a person (#622): identity/erasure.py,
behind the routes, with a real database. Keycloak is a stand-in."""

import datetime as dt

import psycopg
import pytest

import jobs
import test_conversation_rules as rules
import test_people_admin
import test_reviews
from identity import accounts, erasure
from test_application_keys import execute, new_key, rows, run

coordinator = rules.coordinator
setup = rules.setup
before_the_app_starts = rules.before_the_app_starts
EMAIL = "mia@example.org"
SECRET = test_reviews.SECRET


class Keycloak(test_people_admin.Keycloak):
    def remove_person(self, sub):
        self._there()
        self.users.pop(sub, None)


@pytest.fixture
def keycloak(monkeypatch):
    k = Keycloak()
    monkeypatch.setattr(accounts, "_keycloak", lambda *_: k)
    monkeypatch.setenv("NETTRADES_KEYCLOAK_URL", "http://keycloak:8080")
    return k


@pytest.fixture
def boss(setup, keycloak):
    return setup.person("boss", setup.default, tenant_role="admin")[0]


@pytest.fixture
def mia(setup, keycloak):
    keycloak.add("mia")
    headers, pid = setup.person("mia", setup.default)
    execute(
        setup.dsn,
        "INSERT INTO nettrades_invitation (invitation_id, email, role, invited_by,"
        " expires_at, accepted_at, accepted_by) VALUES (%s, %s, 'member', 't',"
        " now() + interval '1 day', now(), %s)",
        "inv_" + "1" * 26,
        EMAIL,
        pid,
    )
    return headers, pid


def path(pid, what="erasure"):
    return f"/identity/people/{pid}/{what}"


def close(setup, boss, pid):
    r = setup.client.post(path(pid, "disable"), headers=boss)
    assert r.status_code == 200, r.text


def start(setup, boss, pid, status=202, **body):
    r = setup.client.post(path(pid), headers=boss, json=body)
    assert r.status_code == status, r.text
    return r.json()


def said(setup, who, pid):
    r = setup.client.get(path(pid), headers=who)
    assert r.status_code == 200, r.text
    return r.json()


def work(setup):
    """What the job does."""
    run(setup.dsn, lambda pool: erasure._erase(jobs.Work(pool, 1, 1, {})))


def everything(setup):
    """The whole database as text, to look for what should be gone."""
    with psycopg.connect(setup.dsn) as conn:
        tables = conn.execute(
            "SELECT relname FROM pg_class WHERE relkind = 'r'"
            " AND relnamespace = 'public'::regnamespace"
        ).fetchall()
        return {
            t: conn.execute(f'SELECT string_agg(x::text, E\'\\n\') FROM "{t}" x').fetchone()[0] or ""  # fmt: skip
            for (t,) in tables
        }


def where(setup, text):
    return {t for t, content in everything(setup).items() if text in content}


def test_what_the_platform_knows_about_a_person_is_deleted(setup, boss, mia, keycloak):
    who, pid = mia
    reviews = test_reviews.Setup(setup.client, setup.dsn)  # she asks an expert
    expert, expert_id = reviews.reviewer("eve")
    item = reviews.asked(headers=who)
    assert reviews.do(expert, item, "answer", verdict="answer", answer=SECRET).is_success  # fmt: skip
    r = setup.client.put(
        f"/ratings/reviews/{item['item_id']}", headers=who, json={"helpful": True}
    )
    assert r.status_code == 204, r.text
    execute(
        setup.dsn,
        "INSERT INTO nettrades_session_rating (principal_id, rating, models, version)"
        " VALUES (%s, 'bad', '{a}', '')",
        pid,
    )
    r = setup.client.post("/ratings/session/ask", headers=who)
    assert r.json()["ask"] and "nettrades_session_ask" in where(setup, pid)
    execute(setup.dsn, "UPDATE nettrades_workspace SET memory_allowed = true")
    r = setup.client.put("/memories/choice", headers=who, json={"wanted": True})
    assert r.status_code == 204, r.text
    r = setup.client.post("/memories", headers=who, json={"text": "I like tea"})
    assert r.status_code == 201, r.text
    assert "nettrades_memory_choice" in where(setup, pid)
    built = {"name": "Mias helper", "instructions": "Be kind"}
    for shared in ("private", "workspace"):
        body = {**built, "shared": shared}
        r = setup.client.post("/studio/assistants", headers=who, json=body)
        assert r.status_code == 201, r.text
    projects = {}  # one of her own, and one that eve is in too
    for name in ("Mias project", "Shared project"):
        r = setup.client.post("/projects", headers=who, json={"name": name})
        assert r.status_code == 201, r.text
        projects[name] = r.json()["project_id"]
        r = setup.upload(who, project=projects[name])
        assert r.status_code == 201, r.text
    shared = projects["Shared project"]
    member = f"/projects/{shared}/members/{expert_id}"
    r = setup.client.put(member, headers=who, json={"role": "member"})
    assert r.status_code == 204, r.text
    execute(  # how a check of each went
        setup.dsn,
        "INSERT INTO nettrades_assistant_check (assistant_id, version, number, good,"
        " outcome) SELECT assistant_id, version, 1, true, '' FROM nettrades_assistant",
    )
    reviews.reviewer("mia")
    waits = reviews.asked(headers=expert)  # and is asked herself
    assert reviews.state(waits) == ("asked", pid)
    new_key(setup.client, who, name="Mias laptop")
    r = setup.client.put("/notifications/mail", headers=who, json={"kinds": []})
    assert r.status_code == 200, r.text
    execute(
        setup.dsn,
        "INSERT INTO nettrades_mail_sent (notification_id, principal_id)"
        " SELECT notification_id, %s FROM nettrades_notification"
        " WHERE principal_id IS NULL LIMIT 1",
        pid,
    )
    assert "nettrades_mail_sent" in where(setup, pid)
    access = {"reader": pid, "reason": "An audit", "days": 1, "people": [expert_id]}
    r = setup.client.post("/conversation-access", headers=boss, json=access)
    assert r.status_code == 201 and where(setup, "mia may read"), r.text
    mine, others = rules.old(setup, who, 3), rules.old(setup, expert, 3)
    assert where(setup, EMAIL) and where(setup, SECRET) and where(setup, "Mias laptop")

    # An open account isn't deleted, and nobody else may do it.
    assert start(setup, boss, pid, 409)["detail"] == "close the account first"
    assert start(setup, who, pid, 403) and start(setup, expert, pid, 403)
    assert setup.client.get(path(pid), headers=who).status_code == 403
    close(setup, boss, pid)
    before = said(setup, boss, pid)
    assert before["closed"] and before["erasure"] is None and before["stays"] == []
    assert before["goes"] == {"conversations": 1, "questions": 1}
    assert before["name"] == "mia"

    day = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=9)
    now = start(setup, boss, pid, received_on=day.isoformat())
    assert now["erasure"]["received_on"] == day.isoformat()
    assert now["erasure"]["started_by_name"] == "boss"
    # Queued, and not done twice.
    ((queued,),) = rows(
        setup.dsn, "SELECT count(*) FROM nettrades_job_run WHERE job = 'people.erase'"
    )
    assert queued == 1
    start(setup, boss, pid, 409)
    work(setup)

    assert rules.stored(setup) == {others} and mine != others
    assert "mia" not in keycloak.users
    for text in (EMAIL, "Mias laptop"):
        # The record of changes says which name a key was given.
        assert where(setup, text) <= {"nettrades_application_key_change"}, text
    assert reviews.state(item) == ("deleted", None)
    assert reviews.state(waits)[0] == "waiting"
    done = everything(setup)
    left = {t for t, content in done.items() if pid in content}
    # What administrators were told about her is gone, about others it isn't.
    told = done["nettrades_notification"]
    assert "eve signed in" in told and "mia" not in told
    assert left <= {
        "nettrades_principal",
        "nettrades_erasure",
        "nettrades_application_key",
        "nettrades_review_item",  # that she asked something, without the text
        "nettrades_review_ask",
        "nettrades_job_run",
        "nettrades_conversation_access",
        "nettrades_assistant",  # the one that others use
        "nettrades_assistant_version",
        "nettrades_project",  # who made it
        "nettrades_project_member",  # who added the others
        "nettrades_file",
    } | {t for t in left if "_change" in t or "event" in t}
    # The project that she shared goes on without her, with what is in it.
    kept = "SELECT project_id FROM {} WHERE state = 'ready'"
    assert rows(setup.dsn, kept.format("nettrades_file")) == [(shared,)]
    there = "SELECT project_id, deleted_at IS NULL FROM nettrades_project"
    assert set(rows(setup.dsn, there)) == {
        (shared, True),
        (projects["Mias project"], False),
    }
    members = "SELECT project_id, principal_id FROM nettrades_project_member"
    assert rows(setup.dsn, members) == [(shared, expert_id)]
    kept = rows(setup.dsn, "SELECT shared FROM nettrades_assistant")
    assert kept == [("workspace",)]
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_assistant_check") == [(0,)]
    after = said(setup, boss, pid)
    assert after["name"] == erasure.NO_NAME and after["erasure"]["finished_at"]
    assert after["erasure"]["deleted"]["conversations"] == 1
    assert after["erasure"]["deleted"]["questions"] == 1

    # She is in no list, and nothing brings her back.
    for closed in ("true", "false"):
        r = setup.client.get(f"/identity/people?closed={closed}", headers=boss)
        assert pid not in r.text
    for what, body in (("enable", None), ("disable", {}), ("password", None)):
        r = setup.client.post(path(pid, what), headers=boss, json=body)
        assert r.status_code == 409, (what, r.text)
    r = setup.client.put(path(pid, "roles"), headers=boss, json={"roles": ["admin"]})
    assert r.status_code == 409
    assert setup.client.get("/conversations", headers=who).status_code in (401, 403)
    done = everything(setup)
    actions = test_people_admin.recorded(setup, pid)
    assert actions[-2:] == ["erase_person", "person_erased"]
    work(setup)
    assert everything(setup) == done


def test_what_a_rule_or_a_hold_keeps_goes_later(setup, boss, mia):
    who, pid = mia
    law = setup.workspace("Law")
    setup.join(pid, law)
    rules.choose(
        setup,
        boss,
        rules.rule(people_delete="no"),
        rules.rule(kind="agents", keep_days=100),
    )
    rules.old(setup, who, 3, workspace=setup.default)
    agents = rules.old(setup, who, 90, agents=True, workspace=setup.default)
    held = rules.old(setup, who, 3, workspace=law)
    body = {"name": "Case 7", "reason": "A claim", "workspaces": [law]}
    r = setup.client.post("/conversation-rules/holds", headers=boss, json=body)
    assert r.status_code == 201, r.text
    hold = r.json()["holds"][0]["hold_id"]
    close(setup, boss, pid)
    today = dt.datetime.now(dt.timezone.utc).date()
    stays = [
        {"what": "conversations", "count": 1, "why": "hold", "holds": ["Case 7"]},
        {
            "what": "conversations",
            "count": 1,
            "why": "rule",
            "until": (today + dt.timedelta(days=11)).isoformat(),
        },
    ]
    found = start(setup, boss, pid)
    # That people may not delete is no reason to keep them after a request.
    assert found["goes"]["conversations"] == 1 and found["stays"] == stays
    work(setup)
    assert rules.stored(setup) == {agents, held}
    found = said(setup, boss, pid)
    # Whose they are has to be known as long as they are kept.
    assert found["name"] == "mia" and found["erasure"]["finished_at"] is None
    assert found["stays"] == stays and found["goes"]["conversations"] == 0
    r = setup.client.get("/identity/people?closed=true", headers=boss).json()
    assert [p["principal_id"] for p in r["people"]] == [pid]
    assert r["people"][0]["erased_at"]

    end = f"/conversation-rules/holds/{hold}/end"
    r = setup.client.post(end, headers=boss, json={"reason": "It is settled"})
    assert r.is_success
    rules.the_days_pass(setup)
    work(setup)
    assert rules.stored(setup) == {agents}
    execute(
        setup.dsn,
        "UPDATE nettrades_conversation SET changed_at = changed_at - interval '20 days'",
    )
    work(setup)
    assert rules.stored(setup) == set() and not where(setup, EMAIL)
    found = said(setup, boss, pid)
    assert found["erasure"]["finished_at"] and found["stays"] == []
    assert found["erasure"]["deleted"]["conversations"] == 3


def test_a_question_to_an_expert_is_held_too(setup, boss, mia):
    who, pid = mia
    reviews = test_reviews.Setup(setup.client, setup.dsn)
    item = reviews.asked(headers=who)
    body = {"name": "Case 8", "reason": "A claim", "people": [pid]}
    setup.client.post("/conversation-rules/holds", headers=boss, json=body)
    r = setup.client.delete(f"/reviews/{item['item_id']}", headers=who)
    assert r.status_code == 409 and "has to keep" in r.json()["detail"]
    close(setup, boss, pid)
    found = start(setup, boss, pid)
    assert found["goes"]["questions"] == 0
    assert [(s["what"], s["why"]) for s in found["stays"]] == [("questions", "hold")]
    work(setup)
    assert reviews.state(item)[0] != "deleted" and where(setup, SECRET)
    assert said(setup, boss, pid)["erasure"]["finished_at"] is None


def test_the_sign_in_service_that_does_not_answer_is_asked_again(
    setup, boss, mia, keycloak
):
    who, pid = mia
    c = rules.old(setup, who, 3)
    keycloak.add("rob")
    rob = setup.person("rob", setup.default)[1]
    close(setup, boss, pid)
    close(setup, boss, rob)
    start(setup, boss, pid)
    start(setup, boss, rob)
    keycloak.away = True
    with pytest.raises(jobs.JobFailed):
        work(setup)
    # The rest is done, and it isn't finished.
    assert c not in rules.stored(setup)
    assert said(setup, boss, pid)["erasure"]["finished_at"] is None
    assert said(setup, boss, rob)["name"] == "rob"
    keycloak.away = False
    work(setup)
    assert not keycloak.users and not where(setup, EMAIL)
    for one in (pid, rob):
        assert said(setup, boss, one)["erasure"]["finished_at"]


def test_only_an_owner_deletes_the_data_of_an_owner(setup, boss, keycloak):
    keycloak.add("olga")
    pid = setup.person("olga", setup.default, tenant_role="owner")[1]
    second = setup.person("otto", setup.default, tenant_role="owner")[0]
    close(setup, second, pid)
    start(setup, boss, pid, 403)
    start(setup, second, pid)


@pytest.mark.parametrize("days", [-2, 366])
def test_the_day_of_the_request(setup, boss, mia, days):
    close(setup, boss, mia[1])
    day = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=days)
    start(setup, boss, mia[1], 422, received_on=day.isoformat())
    start(setup, boss, mia[1], 422, received_on="yesterday")
    start(setup, boss, mia[1], 422, because="x")


def test_the_record_names_who_was_invited_as_long_as_that_is_known(
    setup, boss, monkeypatch
):
    monkeypatch.setenv("NETTRADES_WEB_URL", "https://ai.example.org")
    body = {"email": "new@example.org", "role": "member", "account": False}
    r = setup.client.post("/identity/invitations", headers=boss, json=body)
    assert r.status_code == 201, r.text
    assert where(setup, "new@example.org") == {"nettrades_invitation"}
    r = setup.client.get("/audit?domain=tenancy&limit=1", headers=boss).json()
    ((change),) = r["changes"]
    assert change["action"] == "create_invitation"
    assert change["target_name"] == "new@example.org"
    assert change["changed_by_name"] == "boss"


def test_a_hold_that_is_made_meanwhile_counts(setup, boss, mia):
    """A hold waits for a deletion that runs, and the next one sees it."""
    who, pid = mia
    c = rules.old(setup, who, 3)
    close(setup, boss, pid)
    start(setup, boss, pid)
    body = {"name": "Case 9", "reason": "A claim", "people": [pid]}
    assert setup.client.post("/conversation-rules/holds", headers=boss, json=body).status_code == 201  # fmt: skip
    work(setup)
    assert rules.stored(setup) == {c}
