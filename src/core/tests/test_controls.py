# -*- coding: utf-8 -*-
"""Every promise about security has a test that exists, or an issue.

docs/governance/controls.yml has the promises; scripts/docs/controls.py makes
the tables of the security page from them."""

import copy
import importlib.util
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "controls", REPO / "scripts" / "docs" / "controls.py"
)
controls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(controls)


@pytest.fixture()
def listed():
    return yaml.safe_load(controls.LISTED.read_text(encoding="utf-8"))


def test_every_promise_has_its_tests_or_its_issue(listed):
    assert controls.problems(listed) == []


def test_every_risk_of_the_list_has_a_control(listed):
    about = set()
    for area in listed["areas"]:
        for control in area["controls"]:
            about |= set(control.get("owasp", []))
    assert about == set(listed["risks"])


def test_the_page_shows_the_list_as_it_is(listed):
    page = controls.PAGE.read_text(encoding="utf-8")
    again = "run python scripts/docs/controls.py --write"
    assert controls.with_tables(page, listed) == page, again


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"tests": []}, "needs tests, or the issue"),
        ({"issue": 1}, "needs tests, or the issue"),
        ({"owasp": ["ASI11"]}, "unknown risk ASI11"),
        ({"tests": ["src/core/tests/test_controls.py::test_gone"]}, "no test"),
        ({"tests": ["src/core/tests/gone.py::test_gone"]}, "no test"),
        ({"tests": ["README.md::test_gone"]}, "no test"),
        ({"id": "roles-decide"}, "listed twice"),
    ],
)
def test_a_promise_without_proof_is_named(listed, change, said):
    wrong = copy.deepcopy(listed)
    wrong["areas"][0]["controls"][0] |= change
    (problem,) = controls.problems(wrong)
    assert said in problem
