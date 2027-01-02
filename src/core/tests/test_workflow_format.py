"""#977: what a workflow is, and that what people built opens for good."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import workflow_examples
import workflow_format as form
import workflow_runs

KEPT = sorted((Path(__file__).parent / "workflows").glob("format-*.json"))
ONE = json.loads(KEPT[0].read_text())
ASK = {"id": "a", "kind": "ask", "instructions": "Say hello."}


def flow(*steps, **more):
    return {"format": 1, "steps": list(steps), **more}


@pytest.mark.parametrize("path", KEPT, ids=lambda p: p.stem)
def test_what_was_kept_by_an_earlier_release_opens_as_it_was(path):
    """Never change or delete one of these files: somebody's workflow looks like
    it. A new format gets a file of its own."""
    kept = json.loads(path.read_text())
    assert form.checked(kept) == kept | {"format": form.FORMAT}


def test_there_is_an_example_of_every_format_and_every_kind_of_step():
    assert [p.stem for p in KEPT] == [f"format-{n + 1}" for n in range(form.FORMAT)]
    used = {(s["kind"], s["v"]) for s in form.walk(form.checked(ONE)["steps"])}
    assert used >= {(name, v + 1) for name, k in form.KINDS.items() for v in range(k.v)}


def test_every_kind_can_be_done():
    alone = {name for name, k in form.KINDS.items() if not k.holds}
    assert alone == set(workflow_runs._WORK)
    assert set(form.KINDS) - alone == {"if", "for_each"}


def test_what_is_left_out_gets_its_usual_value():
    (step,) = form.checked({"steps": [ASK]})["steps"]
    assert step == ASK | {"v": 1, "title": "Ask a model"}


LOOP = {"id": "l", "kind": "for_each", "list": "{{a}}"}
IF = {"id": "i", "kind": "if", "value": "{{a}}", "is": "empty"}


@pytest.mark.parametrize(
    "workflow, step, says",
    [
        (flow(), "", "at least one step"),
        (flow(ASK, ASK), "a", "two steps have this id"),
        (flow(ASK | {"id": "item"}), "", "small letters"),
        (flow(ASK | {"id": "A b"}), "", "small letters"),
        (flow(ASK | {"instructions": " "}), "a", "1 to"),
        (flow({"id": "a", "kind": "ask"}), "a", "instructions is missing"),
        (flow(ASK | {"instructions": "{{b}}"}), "a", "no step before it"),
        # A step further down, and one that only the other branch does.
        (flow(ASK | {"instructions": "{{b}}"}, ASK | {"id": "b"}), "a", "no step before it"),
        (
            flow(
                ASK,
                IF | {"steps": [ASK | {"id": "b"}], "otherwise": [ASK | {"id": "c", "instructions": "{{b}}"}]},
            ),
            "c",
            "no step before it",
        ),
        # What is inside a loop isn't there after it: the loop itself is.
        (flow(ASK, LOOP | {"steps": [ASK | {"id": "b"}]}, ASK | {"id": "c", "instructions": "{{b}}"}), "c", "no step before it"),
        (flow(ASK | {"instructions": "{{item}}"}), "a", "only there inside"),
        (flow(ASK | {"instructions": "{{input.x}}"}), "a", "isn't asked for that"),
        (flow(ASK | {"instructions": "{{a b}}"}), "a", "isn't a reference"),
        (flow(ASK, LOOP | {"steps": []}), "l", "at least one step inside"),
        (flow(ASK, LOOP | {"list": "a", "steps": [ASK | {"id": "b"}]}), "l", "must name what"),
        (flow(ASK, LOOP | {"most": 101, "steps": [ASK | {"id": "b"}]}), "l", "from 1 to 100"),
        (flow(ASK, IF | {"is": "like", "steps": [ASK | {"id": "b"}]}), "i", "must be one of"),
        (flow({"id": "s", "kind": "system", "capability": "crm.leads.update"}), "s", "only read"),
        (flow({"id": "s", "kind": "system", "capability": "web.search"}), "s", "can't search the web"),
        (flow(ASK | {"gives": {}}), "a", "no field and no list"),
        (flow(ASK | {"gives": {"fields": {"A b": ""}}}), "a", "small letters"),
        (flow(ASK, asks=[{"name": "x"}, {"name": "x"}]), "", "twice"),
    ],
)  # fmt: skip
def test_what_is_wrong_is_found_before_it_runs_and_the_step_is_named(
    workflow, step, says
):
    with pytest.raises(form.Invalid, match=says) as e:
        form.checked(workflow)
    assert e.value.step == step


@pytest.mark.parametrize(
    "workflow",
    [
        {"format": 2, "steps": [ASK]},
        flow(ASK | {"kind": "teleport"}),
        flow(ASK | {"v": 2}),
        flow(ASK | {"colour": "red"}),
        flow(ASK, more="x"),
    ],
)
def test_what_a_later_release_may_know_is_refused_and_never_dropped(workflow):
    with pytest.raises(form.Unknown):
        form.checked(workflow)


def test_it_is_limited_in_size_and_depth():
    many = [ASK | {"id": f"a{n}"} for n in range(form.MAX_STEPS + 1)]
    form.checked(flow(*many[:-1]))
    with pytest.raises(form.Invalid, match="at most 100 steps"):
        form.checked(flow(*many))
    deep = ASK | {"id": "x"}
    for n in range(form.MAX_DEPTH):
        deep = IF | {"id": f"i{n}", "steps": [deep]}
    with pytest.raises(form.Invalid, match="levels deep"):
        form.checked(flow(ASK, deep))


def test_what_a_person_fills_in():
    w = form.checked(
        flow(ASK, asks=[{"name": "who"}, {"name": "why", "needed": False}])
    )
    assert form.filled_in(w, {"who": " Ada "}) == {"who": "Ada", "why": ""}
    for wrong, says in (({}, "who has 1 to"), ({"who": "x", "z": "y"}, "doesn't ask")):
        with pytest.raises(form.Invalid, match=says):
            form.filled_in(w, wrong)


def test_references_stand_for_values():
    values = {"leads": [{"name": "Ada", "n": 3}], "input": {"x": "y"}}

    def put(text):
        return form.put_in(text, values)

    assert put("{{leads.0.n}}") == 3 and put("{{leads.count}}") == 1
    assert put("Dear {{ leads.0.name }}!") == "Dear Ada!"
    assert put({"a": ["{{input.x}}"]}) == {"a": ["y"]}
    # What isn't there is nothing, and no mistake.
    assert put("{{leads.7.name}}") is None and put("<{{leads.0.no}}>") == "<>"


@pytest.mark.parametrize(
    "value, how, than, right",
    [
        (3, "more", "2", True),
        ("10", "more", "9", True),
        ("ten", "more", "9", False),
        (None, "less", "9", False),
        (3.0, "equal", "3", True),
        ("Yes", "equal", "yes ", True),
        ("no", "not_equal", "yes", True),
        ("A late bill", "contains", "LATE", True),
        ("x", "contains", "", False),
        ([], "empty", "", True),
        (0, "empty", "", False),
        ({"a": 1}, "not_empty", "", True),
    ],
)
def test_comparisons(value, how, than, right):
    assert form.holds_true(value, how, than) is right


def test_a_screen_can_draw_every_step():
    told = form.described()
    assert [k["kind"] for k in told["kinds"]] == list(form.KINDS)
    for field in (f for k in told["kinds"] for f in k["fields"]):
        assert field["about"] and field["form"], field
    # launcher/test-e2e/workflows-stand-in.js answers the page with this file. When
    # a kind or an example changes:
    #   json.dumps(form.described() | {"examples": EXAMPLES}, indent=2)
    kept = Path(__file__).parent / "workflows" / "steps.json"
    now = told | {"examples": list(workflow_examples.EXAMPLES)}
    assert json.loads(kept.read_text(encoding="utf-8")) == now


@pytest.mark.parametrize("one", workflow_examples.EXAMPLES, ids=lambda e: e["name"])
def test_an_example_can_be_kept_as_it_is(one):
    assert form.checked(one["workflow"]) == one["workflow"]
    assert one["name"] and one["about"]
