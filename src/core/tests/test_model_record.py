"""#239: the record of a trained model: what it was made from, what was kept out, how
it compares, who did what, and what people have to answer."""

from __future__ import annotations

import re

import model_record
import test_training as screen
from test_application_keys import execute, infra
from test_comparison import circle
from test_learning import loop
from test_reviews import coordinator
from test_training import console

__all__ = ["circle", "console", "coordinator", "infra", "loop"]  # fixtures


def read(client, headers, name, status=200):
    r = client.get(f"/training/records/{name}", headers=headers)
    assert r.status_code == status, r.text
    return r.json()["markdown"] if status == 200 else r.json()["detail"]


def test_a_model_from_a_file(console):
    client, dsn, admin = console
    assert screen.order(console, "start", **screen.start(console, rank=32)).is_success
    progress = {"step": 9, "steps": 9, "flops": 2.5e15}
    base = {**screen.MODEL, "licence": "Apache-2.0"}
    screen.come(dsn, trainings=[screen.one(progress=progress)], models=[base])
    text = read(client, admin, "mine")
    for said in (
        "| Made from | Small (small) |",
        "| Licence of that model | Apache-2.0 |",
        "| Examples | help desk: 12 |",
        "| Rank of the adapter | 32 |",
        "| Computing | 2.5e+15 operations. A third of 10^23 is 13,333,333 times that |",
        "wasn't compared",
        "Training ordered | ada",
        "data protection impact assessment",
    ):
        assert said in text, text
    assert "experts of the workspace" not in text and "Question" not in text
    assert "can ask it" not in text  # everybody may


def test_a_model_from_a_file_of_one_workspace(loop):
    console = (loop.client, loop.dsn, loop.admin)
    assert screen.add(console, name="ours", workspace_id=loop.workspace).is_success
    loop.start("ours")
    text = read(loop.client, loop.admin, "ours")
    assert "Only people of the workspace" in text and "can ask it" in text
    assert "answers of the experts" not in text


def test_a_model_from_experts(circle):
    circle.server_asks()
    circle.job()
    circle.judge_all(lambda n: "new")
    client, admin = circle.client, circle.loop.admin
    text = read(client, admin, "new")
    ((_, _, number),) = circle.loop.found()
    learned, kept_back = map(
        int, re.search(r"from (\d+) answers .*?\. (\d+) were kept back", text).groups()
    )
    assert learned + kept_back == number and 20 <= kept_back < learned
    for said in (
        "The new model is better.",
        "| That of old was better | 0 |",
        "marked as sensitive personal data",
        "Comparison ordered",
    ):
        assert said in text, text
    assert "may not be used any more" not in text
    # Nothing of what people wrote.
    assert "The expert's answer." not in text and "Question " not in text
    execute(
        circle.dsn,
        "UPDATE nettrades_review_item SET objected_at = now() WHERE item_id ="
        " (SELECT min(item_id) FROM nettrades_learned_item WHERE learned)",
    )
    assert "**1 of these answers" in read(client, admin, "new")


def test_the_record_stays_when_the_training_is_deleted(console):
    client, dsn, admin = console
    assert screen.order(console, "start", **screen.start(console)).is_success
    screen.come(dsn, trainings=[])
    text = read(client, admin, "mine")
    assert "| Made from | Small (small) |" in text


def test_names_that_nobody_used(console):
    client, _, admin = console
    for name in ("mine", "A name"):
        r = client.get(f"/training/records/{name}", headers=admin)
        assert r.status_code == 404, name


def test_what_people_typed_cant_change_the_page():
    table = model_record._table([("a", "b"), ("x | y\n# z", "<b>[l](u)</b>")])
    assert table.count("\n") == 2
    assert table.endswith("| x \\| y # z | \\<b\\>\\[l\\](u)\\</b\\> |")
