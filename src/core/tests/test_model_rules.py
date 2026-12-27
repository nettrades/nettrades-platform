"""#437: the administrator decides which model answers (model_rules.py).

Part 1 tests a rule, and what the AI Router makes of it, with plain records.

Part 2 tests how the Coordinator finds out which models its NODEs have.

Part 3 runs the real app against fresh databases with the fake engines of
test_ai_router.py: two registered gateways ("alpha" and "beta") that serve
big-model, and NODEs that serve small-model. Every byte sent to an engine is
seen there.
"""

from __future__ import annotations

import asyncio
import itertools

import httpx
import psycopg
import pytest
import yaml
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool

import db_roles
import model_rules
import operational_mode
import placement
import schema_migrate as sm
from identity import access
from test_ai_router import (
    AUTH,
    BIG,
    INFRA,
    QUESTION,
    SMALL,
    World,
    entry,
    provider,
    running,
)
from test_application_keys import make_key, setup_people

OWN = "acme-assistant@v3"  # trained on the organisation's own data
ORGANISATION = model_rules.ORGANISATION


def rule(choice="any", models=(), default=None, **extra):
    """A complete rule, as the administrator sends it."""
    return model_rules.DEFAULTS | {
        "choice": choice,
        "models": list(models),
        "default_model": default,
        **extra,
    }


def stored(choice="any", models=(), default=None, scope=ORGANISATION, **extra):
    """The same rule as it is kept in memory."""
    checked = model_rules.validate(rule(choice, models, default, **extra))
    return checked | {"scope": scope}


USE_DEFAULT = {"other_models": "use_default"}
AUTO_LIST = [entry(BIG), entry(SMALL), entry(OWN)]


# =============================================================================
# Part 1: the rule
# =============================================================================
@pytest.mark.parametrize(
    "ruled, asked, answers",
    [
        # Nobody made a rule: everyone chooses, as before.
        (stored(), BIG, BIG),
        (stored(), None, "installation-default"),
        (stored(default=SMALL), None, SMALL),
        (stored(default="auto"), None, [BIG, SMALL, OWN]),
        (stored(), "auto", [BIG, SMALL, OWN]),
        # One model for everything.
        (stored("fixed", [OWN]), OWN, OWN),
        (stored("fixed", [OWN]), None, OWN),
        (stored("fixed", [OWN]), "auto", OWN),
        # People choose from a list.
        (stored("listed", [OWN, SMALL], OWN), SMALL, SMALL),
        (stored("listed", [OWN, SMALL], OWN), None, OWN),
        # "auto" stands only for the models of the list.
        (stored("listed", [OWN, SMALL], OWN), "auto", [SMALL, OWN]),
        (stored("listed", [OWN, SMALL], "auto"), None, [SMALL, OWN]),
        # The router chooses.
        (stored("auto"), None, [BIG, SMALL, OWN]),
        (stored("auto"), "auto", [BIG, SMALL, OWN]),
    ],
)
def test_which_model_answers(ruled, asked, answers):
    d = model_rules.decide(ruled, asked, AUTO_LIST, "installation-default")
    if isinstance(answers, list):
        assert d.model == "auto" and [e["model"] for e in d.entries] == answers
    else:
        assert (d.model, d.entries) == (answers, ())
    assert d.replaced == ""  # the caller got what it asked for


@pytest.mark.parametrize(
    "ruled, says",
    [
        (stored("fixed", [OWN]), f"answers every request with the model '{OWN}'"),
        (
            stored("listed", [OWN, SMALL], OWN),
            f"Ask for one of these, .*{OWN}, {SMALL}",
        ),
        (stored("auto"), "the AI Router chooses the model"),
        (stored("fixed", [OWN], scope="wsp_1"), "^Your workspace answers"),
    ],
)
def test_another_model_is_refused_or_replaced_never_silently(ruled, says):
    with pytest.raises(model_rules.NotAllowed, match=says):
        model_rules.decide(ruled, BIG, AUTO_LIST)
    d = model_rules.decide(ruled | USE_DEFAULT, BIG, AUTO_LIST)
    assert d.model == ruled["default_model"]
    assert repr(BIG) in d.replaced


def test_a_long_list_is_not_written_out():
    names = [f"model-{n}" for n in range(30)]
    with pytest.raises(model_rules.NotAllowed) as refused:
        model_rules.decide(stored("listed", names, names[0]), BIG, ())
    assert "model-9 and 20 more" in str(refused.value)


@pytest.mark.parametrize(
    "ruled, answers",
    [
        (stored("auto"), "installation-default"),
        (stored("listed", [OWN, SMALL], "auto"), OWN),
        (stored(default="auto"), "installation-default"),
    ],
)
def test_auto_without_anything_to_choose_from(ruled, answers):
    """The router's list is empty, or names no model that the rule allows.
    The installation's default is no way around a list."""
    d = model_rules.decide(ruled, None, [], "installation-default")
    assert (d.model, d.entries) == (answers, ())
    other = [entry("model-nobody-listed")]
    if ruled["choice"] == "listed":
        assert model_rules.decide(ruled, "auto", other).model == answers


@pytest.mark.parametrize(
    "wrong, says",
    [
        ({"choice": "sometimes"}, "choice is one of"),
        ({"other_models": "ignore"}, "other_models is"),
        ({"choice": "fixed"}, "exactly one model"),
        ({"choice": "fixed", "models": [BIG, OWN]}, "exactly one model"),
        ({"choice": "fixed", "models": [BIG], "default_model": OWN}, "is its model"),
        ({"choice": "listed"}, "at least one model"),
        ({"choice": "listed", "models": [BIG]}, "default_model must be"),
        (
            {"choice": "listed", "models": [BIG], "default_model": OWN},
            "default_model must be",
        ),
        ({"choice": "auto", "default_model": BIG}, "the default is 'auto'"),
        ({"choice": "auto", "models": [BIG]}, "models must be empty"),
        ({"models": [BIG]}, "models must be empty"),
        ({"choice": "listed", "models": ["auto"]}, "not a model"),
        ({"choice": "listed", "models": [BIG, BIG]}, "twice"),
        ({"choice": "listed", "models": ["two words"]}, "not valid"),
        ({"choice": "listed", "models": "big-model"}, "list of at most"),
        ({"choice": "listed", "models": [f"m{n}" for n in range(101)]}, "at most 100"),
        ({"temperature": 2.1}, "from 0 to 2"),
        ({"temperature": float("nan")}, "from 0 to 2"),
        ({"temperature": "0"}, "must be a number"),
        ({"temperature": True}, "must be a number"),
        ({"seed": -1}, "from 0 to"),
        ({"seed": 2**31}, "from 0 to"),
        ({"seed": 1.5}, "whole number"),
        ({"surprise": 1}, "exactly"),
    ],
    ids=str,
)
def test_a_wrong_rule_is_refused_with_a_reason(wrong, says):
    with pytest.raises(ValueError, match=says):
        model_rules.validate(model_rules.DEFAULTS | wrong)
    with pytest.raises(ValueError, match="exactly"):
        model_rules.validate({"choice": "any"})


# -----------------------------------------------------------------------------
# What the router makes of it
# -----------------------------------------------------------------------------
def test_no_failure_changes_the_model_of_a_fixed_rule():
    """Engines that fail or are slow, busy NODEs: whatever happens, only
    engines with the organisation's model are asked."""
    engines = [
        provider("alpha", models=(BIG, OWN)),
        provider("beta", models=(OWN,)),
        provider("gamma", models=(BIG,)),
    ]
    for asked, failed, busy, local in itertools.product(
        (OWN, BIG, None, "auto"),
        itertools.chain.from_iterable(
            itertools.combinations(("alpha", "beta", "NODEs"), n) for n in range(4)
        ),
        (0, 9),
        ((SMALL,), (SMALL, OWN)),
    ):
        w = World(
            *engines,
            local=local,
            auto_models=AUTO_LIST,
            rule=stored("fixed", [OWN], **USE_DEFAULT),
        )
        w.queue.in_flight = busy
        for name in failed:
            w.failed(name, model=OWN)
        plan = w.plan(asked)
        assert {p.model for p in plan.placements} == {OWN}
        assert {p.engine for p in plan.placements} == {"alpha", "beta"} | (
            {"NODEs"} if OWN in local else set()
        )
        assert bool(plan.replaced) == (asked == BIG)


def test_when_nothing_has_the_model_nothing_else_answers():
    """The NODEs' engine would answer with the model it has, under any name.
    So a request goes there only for a model it is known to have."""
    w = World(provider("alpha"), rule=stored("fixed", [OWN], **USE_DEFAULT))
    for asked in (BIG, None, "auto", OWN):
        with pytest.raises(placement.NoPlacement) as refused:
            w.plan(asked)
        assert any(OWN in e.reason for e in refused.value.excluded)


def test_auto_never_leaves_the_list_even_when_only_others_are_free():
    w = World(
        provider("alpha", models=(BIG,)),
        provider("beta", models=(OWN,)),
        local=(SMALL,),
        auto_models=AUTO_LIST,
        rule=stored("listed", [OWN], "auto"),
    )
    w.failed("beta", model=OWN)
    assert [(p.engine, p.model) for p in w.plan("auto").placements] == [("beta", OWN)]


def test_the_settings_of_the_rule_are_in_the_plan():
    w = World(local=(BIG,), rule=stored(temperature=0, seed=7))
    assert w.plan(BIG).settings == {"temperature": 0.0, "seed": 7}
    assert World(local=(BIG,)).plan(BIG).settings == {}


@pytest.mark.parametrize(
    "ruled, names",
    [
        (stored(), {BIG, SMALL, "auto"}),
        (stored("fixed", [BIG]), {BIG}),
        (stored("fixed", [OWN]), set()),  # nothing serves it yet
        (stored("listed", [SMALL, OWN], SMALL), {SMALL, "auto"}),
        (stored("auto"), {"auto"}),
    ],
)
def test_callers_are_offered_what_they_may_use(ruled, names):
    assert model_rules.allowed(ruled, {BIG, SMALL}, AUTO_LIST) == names


def test_a_workspace_follows_its_own_rule():
    everyone, legal = stored("fixed", [BIG]), stored("fixed", [OWN], scope="wsp_legal")
    rules = model_rules.Rules(everyone, {"wsp_legal": legal})
    assert rules.of("wsp_legal") is legal
    assert rules.of("wsp_sales") is rules.of(None) is everyone


def test_a_slow_read_never_undoes_a_later_change():
    earlier, later = model_rules.Rules(stored()), model_rules.Rules(stored("auto"))
    try:
        model_rules._remember(later, 2.0)
        model_rules._remember(earlier, 1.0)
        assert model_rules.rule_for()["choice"] == "auto"
    finally:
        model_rules.reset()


def test_the_last_rules_stay_in_force_while_the_database_is_away(caplog):
    class Away:
        def connection(self):
            raise psycopg.OperationalError("no database")

    async def go():
        for _ in range(3):
            await model_rules.refresh(Away())

    try:
        # Never read: a request is not answered, there could be a rule.
        model_rules.expect()
        asyncio.run(go())
        with pytest.raises(placement.NoPlacement, match="can't be read yet"):
            placement.situation()
        # Read once: that stays.
        model_rules._remember(model_rules.Rules(stored("fixed", [OWN])), 1.0)
        asyncio.run(go())
        assert placement.situation().rule["models"] == [OWN]
        assert caplog.text.count("can't be read") == 1  # not every few seconds
    finally:
        model_rules.reset()


# =============================================================================
# Part 2: the NODEs' models
# =============================================================================
@pytest.fixture
def nodes(monkeypatch):
    """The NODEs' engine. ``nodes.answer`` is what it says; every request to
    it is in ``nodes.seen``."""

    class Nodes:
        def __init__(self):
            self.answer, self.seen = None, []

        async def __call__(self, request):
            self.seen.append(request)
            if isinstance(self.answer, httpx.Response):
                return self.answer
            if isinstance(self.answer, Exception):
                raise self.answer
            return httpx.Response(200, json={"object": "list", "data": self.answer})

        def ask(self, answer):
            self.answer = answer
            asyncio.run(placement.ask_nodes())
            return set(placement.local_models())

    for name in ("NETTRADES_LOCAL_MODELS", "OPENAI_BASE_URL", "DYNAMO_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "http://nodes:8080/v1")
    monkeypatch.setenv("MODEL_NAME", SMALL)
    monkeypatch.setattr(operational_mode, "cached_mode", lambda: "sovereign")
    found = Nodes()
    placement.configure(transport=httpx.MockTransport(found))
    yield found
    placement.configure()


def test_the_nodes_engine_says_which_models_it_has(nodes, monkeypatch):
    assert placement.local_models() == {SMALL}  # before it was asked
    monkeypatch.setenv("DYNAMO_API_KEY", "the-key-of-the-nodes")
    assert nodes.ask([{"id": OWN, "aliases": ["acme", 5]}, {"id": BIG}]) == {
        OWN,
        "acme",
        BIG,
    }
    (request,) = nodes.seen
    assert str(request.url) == "http://nodes:8080/v1/models"
    assert request.headers["authorization"] == "Bearer the-key-of-the-nodes"


@pytest.mark.parametrize(
    "answer",
    [
        httpx.ConnectError("starting"),
        httpx.Response(503, json={"error": {"message": "Loading model"}}),
        httpx.Response(200, content=b"<html>"),
        httpx.Response(200, json={"models": []}),
        [],
        [{"id": "a name with spaces"}, {"id": "auto"}, {"id": None}],
    ],
    ids=str,
)
def test_without_a_useful_answer_the_last_one_stays(nodes, answer):
    assert nodes.ask(answer) == {SMALL}
    nodes.ask([{"id": OWN}])
    assert nodes.ask(answer) == {OWN}


def test_the_administrators_list_of_the_nodes_models_counts(nodes, monkeypatch):
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", f"{BIG}, {OWN}")
    assert nodes.ask([{"id": SMALL}]) == {BIG, OWN}
    assert nodes.seen == []


def test_an_engine_outside_is_not_asked_when_the_mode_forbids_it(nodes, monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://api.elsewhere.example/v1")
    assert nodes.ask([{"id": OWN}]) == {SMALL}
    assert nodes.seen == []


def test_the_installation_passes_these_settings_on():
    """Without its line in the Compose file, a setting in .env does nothing."""
    compose = yaml.safe_load((INFRA.parents[1] / "docker-compose.yaml").read_text())
    services = compose["services"]
    environment = dict(
        line.split("=", 1) for line in services["langgraph-server"]["environment"]
    )
    for name in (
        "NETTRADES_DEFAULT_MODEL",
        "NETTRADES_LOCAL_MODELS",
        "NETTRADES_LOCAL_QUEUE_TARGET",
    ):
        assert environment[name] == f"${{{name}:-}}"
    # The name under which the engine serves its model.
    command = services["llama-cpp"]["command"]
    assert environment["MODEL_NAME"] == command[command.index("-a") + 1]


# =============================================================================
# Part 3: the service
# =============================================================================
def put(app, wanted, scope=ORGANISATION, **query):
    return app.client.put(
        f"/model-rules/{scope}", headers=AUTH, json=wanted, params=query
    )


def make(app, *args, scope=ORGANISATION, **extra):
    """Set a rule and return what the administrator then sees."""
    r = put(app, rule(*args, **extra), scope, even_if_not_served=True)
    assert r.status_code == 200, r.text
    return r.json()


def names(app, headers=AUTH):
    r = app.client.get("/v1/models", headers=headers)
    return [m["id"] for m in r.json()["data"]]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
def test_one_model_answers_whatever_a_request_asks_for(running, stream):
    make(running, "fixed", [BIG], **USE_DEFAULT)
    r = running.ask(model=SMALL, stream=stream)  # the NODEs have it, and are free
    assert r.status_code == 200 and running.text(r) == "from alpha"
    assert [b["model"] for b in running.engines.bodies] == [BIG]
    if not stream:
        assert r.json()["model"] == BIG  # the caller sees who answered
    # The record has the model that was asked for and the one that answered.
    running.records(1)
    assert running.rows(
        "SELECT model, served_model FROM nettrades_inference_request"
    ) == [(SMALL, BIG)]


def test_when_its_engine_fails_only_another_one_with_that_model_answers(running):
    make(running, "fixed", [BIG], **USE_DEFAULT)
    running.engines.how["alpha"] = 500
    assert running.text(running.ask(model=SMALL)) == "from beta"
    running.engines.how["beta"] = 500
    assert running.ask(model=SMALL).status_code == 502
    assert "nodes" not in running.engines.names  # they only have small-model


def test_a_refusal_says_what_to_ask_for(running):
    make(running, "fixed", [BIG])
    r = running.ask(model=SMALL)
    error = r.json()["error"]
    assert (r.status_code, error["code"]) == (403, "model_not_allowed")
    assert f"'{BIG}'" in error["message"] and running.engines.calls == []
    ((provider_, status, http_status, _tries, served),) = running.records(1)
    assert (provider_, status, http_status, served) == (None, "no_placement", 403, None)
    # Without a name, and with "auto", the organisation's model answers.
    for model in (None, "auto"):
        assert running.ask(model=model).json()["model"] == BIG


def test_every_answer_has_the_settings_of_the_rule(running):
    make(running, temperature=0, seed=42)
    for model, more in ((BIG, {"temperature": 1.3, "max_tokens": 50}), (SMALL, {})):
        assert running.ask(model=model, **more).status_code == 200
        sent = running.engines.bodies[-1]
        assert (sent["temperature"], sent["seed"]) == (0, 42)
        assert sent.get("max_tokens") == more.get("max_tokens")
    make(running)
    running.ask(temperature=1.3)
    assert running.engines.bodies[-1]["temperature"] == 1.3


def test_a_workspace_has_its_own_model(running):
    people = setup_people(running.dsn)
    keys = {
        name: {
            "Authorization": "Bearer "
            + make_key(
                running.dsn,
                people["user"],
                scopes=("inference", "models:read"),
                workspace_id=people[name],
            )[0]
        }
        for name in ("default", "other")
    }
    make(running, "fixed", [BIG])
    shown = make(running, "fixed", [SMALL], scope=people["other"])
    assert [(w["name"], w["models"]) for w in shown["workspaces"]] == [
        ("Research", [SMALL])
    ]
    assert running.ask(model=None, headers=keys["default"]).json()["model"] == BIG
    assert running.ask(model=None, headers=keys["other"]).json()["model"] == SMALL
    assert names(running, keys["default"]) == names(running) == [BIG]
    assert names(running, keys["other"]) == [SMALL]
    refused = running.ask(model=BIG, headers=keys["other"]).json()["error"]["message"]
    assert refused.startswith("Your workspace answers every request")

    # Without its own rule it follows the organisation's again.
    r = running.client.delete(f"/model-rules/{people['other']}", headers=AUTH)
    assert r.status_code == 200 and r.json()["workspaces"] == []
    assert names(running, keys["other"]) == [BIG]
    r = running.client.delete(f"/model-rules/{people['other']}", headers=AUTH)
    assert r.status_code == 404


def test_the_model_list_says_which_model_answers_by_default(running, monkeypatch):
    def default():
        r = running.client.get("/v1/models", headers=AUTH)
        return r.json()["default_model"]

    # Without a rule: the installation's, or the only model the NODEs have.
    assert default() == SMALL
    assert running.text(running.ask(model=None)) == "from nodes"
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", f"{SMALL}, {OWN}")
    assert default() is None  # which of the two is loaded isn't known
    monkeypatch.setenv("NETTRADES_DEFAULT_MODEL", BIG)
    assert default() == running.ask(model=None).json()["model"] == BIG
    # With one: the administrator's, also while nothing serves it.
    make(running, "fixed", [OWN])
    assert default() == OWN
    make(running, "listed", [BIG, SMALL], SMALL)
    assert default() == SMALL
    make(running, default="auto")
    assert default() == BIG  # the router has no list to choose from yet


def test_every_change_can_be_seen_and_undone(running):
    first = make(running, "listed", [BIG, SMALL], "auto", temperature=0.2)
    assert first["organisation"]["changed_by"] and first["organisation"]["changed_at"]
    make(running, "fixed", [BIG])
    running.client.delete("/model-rules/organisation", headers=AUTH)

    def changes():
        r = running.client.get("/model-rules/changes", headers=AUTH)
        return r.json()["changes"]

    listed = model_rules.validate(rule("listed", [BIG, SMALL], "auto", temperature=0.2))
    fixed = model_rules.validate(rule("fixed", [BIG]))
    assert [(c["previous"], c["rule"]) for c in changes()] == [
        (fixed, None),
        (listed, fixed),
        (None, listed),
    ]
    # An earlier rule goes back as it is.
    assert put(running, changes()[0]["previous"]).status_code == 200
    now = running.client.get("/model-rules", headers=AUTH).json()["organisation"]
    assert {k: now[k] for k in model_rules.DEFAULTS} == fixed
    # Taking away a rule that isn't there is no change.
    for expected in (200, 404):
        r = running.client.delete("/model-rules/organisation", headers=AUTH)
        assert r.status_code == expected
    assert len(changes()) == 5


def test_a_screen_sees_every_workspace_and_who_changed_what(running):
    people = setup_people(running.dsn)
    assert running.client.get("/model-rules", headers=AUTH).json()["version"] == 0
    ada = {**AUTH, "X-NETTRADES-On-Behalf-Of": "Ada%20L."}
    path = f"/model-rules/{people['other']}"
    r = running.client.put(path, headers=ada, json=rule("fixed", [BIG]))
    seen = running.client.get("/model-rules", headers=AUTH).json()
    assert r.json() == seen
    (own,) = seen["workspaces"]
    assert (own["name"], own["changed_by_name"]) == ("Research", "Ada L.")
    assert seen["workspaces_without_a_rule"] == [
        {"workspace_id": people["default"], "name": "Default"}
    ]
    (change,) = running.client.get("/model-rules/changes", headers=AUTH).json()[
        "changes"
    ]
    assert (change["workspace_name"], change["changed_by_name"]) == (
        "Research",
        "Ada L.",
    )


def test_two_administrators_do_not_overwrite_each_other(running):
    """Both opened the screen before the first one saved. The second one is
    told, and looks again: any change of any rule counts, also one that was
    taken away."""

    def version():
        return running.client.get("/model-rules", headers=AUTH).json()["version"]

    opened = version()
    assert put(running, rule("fixed", [BIG]), version=opened).status_code == 200
    late = put(running, rule("fixed", [SMALL]), version=opened)
    assert late.status_code == 409
    assert late.json()["detail"]["code"] == "changed_meanwhile"
    r = running.client.delete(
        "/model-rules/organisation", headers=AUTH, params={"version": opened}
    )
    assert r.status_code == 409
    now = running.client.get("/model-rules", headers=AUTH).json()
    assert now["organisation"]["models"] == [BIG]
    assert len(running.rows("SELECT 1 FROM nettrades_model_rule_change")) == 1
    # With today's version it works, and so does a program without one.
    assert put(running, rule("fixed", [SMALL]), version=version()).status_code == 200
    assert put(running, rule("fixed", [BIG])).status_code == 200


def test_a_slip_of_the_pen_does_not_stop_everyones_work(running):
    typo = rule("fixed", ["big-modle"])
    r = put(running, typo)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "not_served"
    assert r.json()["detail"]["not_served_now"] == ["big-modle"]
    assert running.ask().status_code == 200
    # A rule may be made before its engine runs, when that is meant.
    r = put(running, typo, even_if_not_served=True)
    assert r.json()["organisation"]["not_served_now"] == ["big-modle"]
    r = running.ask(model=None)
    assert r.status_code == 503 and running.engines.names == ["alpha"]


@pytest.mark.parametrize(
    "wrong, status",
    [
        (rule("fixed", []), 422),
        (rule(surprise=1), 422),
        (rule(temperature="cold"), 422),
        ({"choice": "any"}, 422),
    ],
    ids=str,
)
def test_a_wrong_rule_changes_nothing(running, wrong, status):
    assert put(running, wrong).status_code == status
    assert running.rows("SELECT 1 FROM nettrades_model_rule_change") == []


@pytest.mark.parametrize("scope", ["wsp_0123456789ABCDEFGHJKMNPQRS", "nonsense"])
def test_there_is_no_rule_for_a_workspace_that_does_not_exist(running, scope):
    assert put(running, rule(), scope).status_code == 404
    assert running.rows("SELECT 1 FROM nettrades_model_rule_change") == []


def test_only_administrators_change_a_rule():
    from routes.model_rules import router

    roles = {
        (route.path, method): set(dep.call.roles)
        for route in router.routes
        for method in route.methods
        for dep in route.dependant.dependencies
        if getattr(dep.call, "accepts_signin", False)
    }
    readers = {"admin", "operator", "auditor"}
    assert roles == {
        ("/model-rules", "GET"): readers,
        ("/model-rules/changes", "GET"): readers,
        ("/model-rules/{scope}", "PUT"): {"admin"},
        ("/model-rules/{scope}", "DELETE"): {"admin"},
    }
    assert not any(access.accepts_application_key(r) for r in router.routes)


def test_nothing_is_answered_before_the_rules_were_read(running):
    model_rules.expect()
    r = running.ask()
    assert r.status_code == 503 and running.engines.calls == []
    assert running.client.get("/v1/models", headers=AUTH).status_code == 503
    running.client.portal.call(model_rules.refresh, running.client.app.state.db.infra)
    assert running.ask().status_code == 200


def test_the_preview_shows_a_rule_before_it_is_saved(running):
    def preview(**sample):
        r = running.client.post("/inference/route-preview", headers=AUTH, json=sample)
        assert r.status_code == 200, r.text
        return r.json()

    draft = rule("fixed", [BIG], temperature=0, **USE_DEFAULT)
    seen = preview(model=SMALL, rule=draft)
    assert seen["rule"] == {"scope": ORGANISATION, "choice": "fixed", "saved": False}
    assert {o["model"] for o in seen["order"]} == {BIG}
    assert f"doesn't allow '{SMALL}'" in seen["replaced"]
    assert seen["settings"] == {"temperature": 0.0}
    seen = preview(model=SMALL, rule=draft | {"other_models": "refuse"})
    assert seen["order"] == [] and f"'{BIG}'" in seen["refusal"]
    # Nothing was saved and nothing was sent.
    assert {o["model"] for o in preview(model=SMALL)["order"]} == {SMALL}
    assert running.engines.calls == []
    r = running.client.post(
        "/inference/route-preview", headers=AUTH, json={"rule": rule("fixed", [])}
    )
    assert r.status_code == 422 and "exactly one model" in r.text


def test_the_supervisor_follows_the_rule_of_the_workspace(running, monkeypatch):
    """Agents and the chat of the supervisor graph: the model of the rule
    answers, on a registered engine and on the NODEs."""
    people = setup_people(running.dsn)
    make(running, "fixed", [BIG], temperature=0, **USE_DEFAULT)
    make(running, "fixed", [SMALL], scope=people["other"], seed=3)
    asked = []

    class Nodes:
        """The NODEs' chat client, set up with another model."""

        model_name = "the-model-of-the-installation"

        def bind(self, **settings):
            asked.append(settings)
            return self

        async def ainvoke(self, prompt):
            return type("Answer", (), {"content": "from the NODEs"})()

    monkeypatch.setattr(placement, "nodes_model", Nodes)

    def ask(**state):
        state["messages"] = [{"role": "user", "content": QUESTION}]
        return running.client.portal.call(placement.answer, state)["analysis"]

    assert ask(model=SMALL) == "from alpha"
    sent = running.engines.bodies[-1]
    assert (sent["model"], sent["temperature"]) == (BIG, 0)
    assert ask(workspace_id=people["other"]) == "from the NODEs"
    assert asked == [{"model": SMALL, "seed": 3}]
    with pytest.raises(model_rules.NotAllowed):
        ask(workspace_id=people["other"], model=BIG)


# -----------------------------------------------------------------------------
# The store
# -----------------------------------------------------------------------------
@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    yield dsn
    model_rules.reset()


def with_pool(dsn, fn):
    async def main():
        async with AsyncConnectionPool(dsn, min_size=4, max_size=8) as pool:
            return await fn(pool)

    return asyncio.run(main())


def test_changes_at_the_same_moment_are_made_one_after_the_other(infra):
    """Every change record holds the rule that was really there before, and
    what is in memory in the end is what is stored."""

    async def go(pool):
        await asyncio.gather(
            *(
                model_rules.set_rule(
                    pool, ORGANISATION, rule("fixed", [f"m{n}"]), changed_by="test"
                )
                for n in range(8)
            )
        )
        return await model_rules.changes(pool), await model_rules.read(pool)

    changes, (row,) = with_pool(infra, go)
    in_order = changes[::-1]
    assert [c["previous"] for c in in_order] == [
        None,
        *(c["rule"] for c in in_order[:-1]),
    ]
    assert (
        model_rules.rule_for()["models"]
        == row["models"]
        == changes[0]["rule"]["models"]
    )


def test_the_services_own_database_role_may_do_it(pg_database, tmp_path):
    """The service signs in as nettrades_app, which owns no table. The
    database is set up as an installation does it (infra-migrate)."""
    dsn = pg_database()

    def quiet(*_):
        pass

    db_roles.ensure_roles(dsn, pg_database(), tmp_path / "db" / "pw", log=quiet)
    sm.migrate(dsn, INFRA, log=quiet, as_role=db_roles.MIGRATE_ROLE)

    async def go(pool):
        await model_rules.set_rule(
            pool, ORGANISATION, rule("fixed", [OWN]), changed_by="test"
        )
        was, now = await model_rules.remove_rule(pool, ORGANISATION, changed_by="test")
        return was, now, len(await model_rules.changes(pool))

    try:
        as_the_service = make_conninfo(dsn, user=db_roles.APP_ROLE)
        nothing = {"version": 2, "rules": [], "others": []}
        assert with_pool(as_the_service, go) == (True, nothing, 2)
    finally:
        model_rules.reset()


def test_a_rule_is_stored_only_together_with_its_change_record(infra):
    with psycopg.connect(infra) as conn:
        conn.execute("ALTER TABLE nettrades_model_rule_change RENAME TO away")

    async def go(pool):
        with pytest.raises(psycopg.Error):
            await model_rules.set_rule(pool, ORGANISATION, rule("auto"), changed_by="t")
        return await model_rules.read(pool)

    assert with_pool(infra, go) == []
    assert model_rules.rule_for() == model_rules.OPEN


def test_one_rule_per_workspace_and_one_for_the_organisation(infra):
    with psycopg.connect(infra) as conn:
        insert = (
            "INSERT INTO nettrades_model_rule (choice, other_models, changed_by)"
            " VALUES ('any', 'refuse', 't')"
        )
        conn.execute(insert)
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(insert)
