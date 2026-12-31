"""The web chat's way to the assistants that people build (#288)."""

import pytest

import test_ui_chat as chat
from test_ui_experts import run, step

ONE = "ast_" + "0" * 26
HERE = "/ui/conversations/studio/assistants"


def test_the_page_reaches_the_assistants():
    requests = [
        ("GET", "?limit=20"),
        ("POST", ""),
        ("GET", f"/{ONE}?version=2"),
        ("PUT", f"/{ONE}"),
        ("DELETE", f"/{ONE}"),
        ("PUT", f"/{ONE}/sharing"),
        ("GET", f"/{ONE}/versions"),
        ("GET", f"/{ONE}/file?version=2"),
        ("POST", "/from-file"),
        ("POST", "/from-file/look"),
        ("POST", f"/{ONE}/versions/2/restore"),
    ]
    out, asked = run(*(step(m, f"{HERE}{p}") for m, p in requests))
    assert [s for s, _, _ in out] == [200] * len(requests)
    assert [(m, u) for m, u, _, _ in asked] == [
        (m, f"http://coordinator:8000/studio/assistants{p}") for m, p in requests
    ]


@pytest.mark.parametrize(
    "method, path",
    [("POST", f"/{ONE}"), ("PUT", ""), ("DELETE", ""), ("GET", "/x"), ("GET", "/..")],
)
def test_nothing_else_is_passed_on(method, path):
    (out,), asked = run(step(method, f"{HERE}{path}"))
    assert out[0] in (404, 405) and asked == []


def test_a_question_goes_to_the_assistant_that_was_chosen():
    chosen = {**chat.QUESTION, "assistant": ONE}
    _, asked = chat.run(chat.ask(chosen), chat.ask(chat.QUESTION))
    assert asked[0][3]["nettrades"] == {"assistant": ONE}
    assert "nettrades" not in asked[1][3]
