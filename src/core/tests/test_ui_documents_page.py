"""#281: the page /documents passes on its own requests only, as the person,
and a file goes through it as it is. The chat asks for an answer from the
documents when the person wants one."""

from __future__ import annotations

import json

import pytest

from test_ui_experts import run, step

FILE = "fil_" + "3" * 26


def test_the_page_and_its_requests_go_as_the_person():
    requests = [
        ("GET", "identity/me"),
        ("GET", f"documents?limit=50&before={FILE}"),
        ("DELETE", f"files/{FILE}"),
    ]
    out, asked = run(*(step(m, f"/ui/documents/{p}") for m, p in requests))
    assert [s for s, _, _ in out] == [200] * len(requests)
    assert [(m, u) for m, u, _, _ in asked] == [
        (m, f"http://coordinator:8000/{p}") for m, p in requests
    ]
    assert {h["authorization"] for _, _, h, _ in asked} == {"Bearer token-of-prn_mia"}
    (page,), asked = run(step("GET", "/documents"))
    assert page[0] == 200 and "documents.js" in page[2] and asked == []


def test_a_document_goes_through_as_it_is():
    there = {"X-NETTRADES-Workspace": "wsp_1", "X-API-Key": "mine"}
    (out,), ((method, url, headers, body),) = run(
        step("PUT", "/ui/documents/upload?name=a%26b.pdf", "the file", more=there)
    )
    assert out[0] == 200 and method == "POST" and body == "the file"
    assert url == "http://coordinator:8000/files?kind=document&name=a%26b.pdf"
    assert headers["authorization"] == "Bearer token-of-prn_mia"
    assert headers["x-nettrades-workspace"] == "wsp_1"
    assert headers["content-length"] == "8" and "x-api-key" not in headers


def test_a_document_comes_back_as_a_download():
    (out,), ((method, url, headers, _),) = run(
        step("GET", f"/ui/documents/content/{FILE}?workspace=wsp_1")
    )
    assert (out[0], method) == (200, "GET")
    assert url == f"http://coordinator:8000/files/{FILE}/content"
    assert headers["x-nettrades-workspace"] == "wsp_1"


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "files"),
        ("POST", "documents/search"),
        ("DELETE", "files/x"),
        ("DELETE", f"files/{FILE}/../../jobs"),
        ("GET", "content/x"),
        ("GET", f"content/{FILE}%2F..%2F..%2Fjobs"),
        ("POST", "upload?name=x"),
    ],
)
def test_nothing_else_is_passed_on(method, path):
    (out,), asked = run(step(method, f"/ui/documents/{path}", "{}"))
    assert out[0] in (404, 405) and asked == []


def test_without_a_sign_in_nothing_is_asked():
    out, asked = run(
        step("GET", "/documents", user=None),
        step("PUT", "/ui/documents/upload?name=x", "x", user=None),
        step("GET", f"/ui/documents/content/{FILE}", user=None),
        step("GET", "/ui/documents/documents", user=None),
    )
    assert all(s in (302, 303, 307, 401) for s, _, _ in out), json.dumps(out)[:500]
    assert asked == []


def test_the_chat_asks_for_the_documents_only_when_the_person_wants_them():
    question = {"messages": [{"role": "user", "content": "When?"}]}
    more = {"Content-Type": "application/json"}
    out, asked = run(
        step("POST", "/ui/chat", json.dumps(question), more=more),
        step(
            "POST", "/ui/chat", json.dumps({**question, "documents": True}), more=more
        ),
    )
    assert [s for s, _, _ in out] == [200, 200]
    bodies = [json.loads(body) for *_, body in asked]
    assert [b.get("nettrades") for b in bodies] == [None, {"documents": {}}]
