"""#616: which models people may run on the organisation's NODEs.

The administrator says any, a list, or one model; the NODEs get it with every
heartbeat answer. What a NODE does with it is tested with the daemon
(nettrades-node/own_models_test.go).
"""

from __future__ import annotations

import psycopg
import pytest

import node_policy as np_
import test_node_policy as base
from test_node_policy import DEFAULT, KEY, q, run

infra = base.infra
ONE = {"name": "One", "sha256": "1" * 64}
TWO = {"name": "Two", "sha256": "ab" * 32}


def sent(rule):
    return {**DEFAULT, "own_models": rule}


@pytest.mark.parametrize(
    "rule",
    [
        {"choice": "listed", "models": [ONE, TWO]},
        {"choice": "listed", "models": []},
        {"choice": "fixed", "models": [ONE]},
        {"choice": "any", "models": []},
    ],
)
def test_a_rule_is_stored_recorded_and_sent(infra, rule):
    async def go(pool):
        np_.configure(pool)
        try:
            await np_.set_policy(pool, sent(rule), changed_by="ada")
            return await np_.for_nodes()
        finally:
            np_.configure(None)

    assert run(infra, go)["own_models"] == rule
    ((previous, now),) = q(
        infra, "SELECT previous, policy FROM nettrades_node_policy_change"
    )
    assert previous["own_models"] == DEFAULT["own_models"]
    assert now["own_models"] == rule


@pytest.mark.parametrize(
    "rule",
    [
        {"choice": "some", "models": []},
        {"choice": "any", "models": [ONE]},
        {"choice": "fixed", "models": []},
        {"choice": "fixed", "models": [ONE, TWO]},
        {"choice": "listed", "models": [ONE, ONE]},
        {"choice": "listed", "models": [{**ONE, "sha256": "1" * 63}]},
        {"choice": "listed", "models": [{**ONE, "name": " "}]},
        {"choice": "listed", "models": [{**ONE, "name": "a\nb"}]},
        {"choice": "listed", "models": [{"name": "One"}]},
        {"choice": "listed", "models": ["One"]},
        {"choice": "listed"},
        "listed",
    ],
)
def test_an_odd_rule_is_refused(monkeypatch, infra, pg_database, rule):
    with pytest.raises(ValueError):
        np_.validate(sent(rule))


def test_the_api_takes_it_and_leaves_it_alone_when_it_is_left_out(
    monkeypatch, infra, pg_database
):
    rule = {"choice": "listed", "models": [{**TWO, "sha256": "AB" * 32}]}
    with base._client(monkeypatch, infra, pg_database) as c:
        r = c.put("/node-policy", headers=KEY, json=sent(rule))
        assert r.status_code == 200, r.text
        assert r.json()["own_models"] == {"choice": "listed", "models": [TWO]}
        without = {k: v for k, v in DEFAULT.items() if k != "own_models"}
        r = c.put("/node-policy", headers=KEY, json=without)
        assert r.json()["own_models"]["models"] == [TWO]
        bad = {"choice": "fixed", "models": []}
        r = c.put("/node-policy", headers=KEY, json=sent(bad))
        assert r.status_code == 422 and "exactly one" in r.json()["detail"]


def test_what_a_later_release_stored_allows_nothing(infra):
    with psycopg.connect(infra) as c:
        c.execute(
            "UPDATE nettrades_node_policy SET own_models ="
            """ '{"choice": "listed", "models": [{"maker": "x"}]}'"""
        )

    async def go(pool):
        np_.configure(pool)
        try:
            return await np_.for_nodes()
        finally:
            np_.configure(None)

    assert run(infra, go)["own_models"] == {"choice": "listed", "models": []}
