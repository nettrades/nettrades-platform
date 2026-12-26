"""What the web app makes of a document that goes with a question (#281): the
Coordinator is asked as the person, and its answer becomes one text that says
where each part is."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[3] / "deploy/docker/nettrades-ui"

_DRIVER = """
import asyncio, json, sys
sys.path.insert(0, sys.argv[1])
import httpx
from app import coordinator
asked = []
status, answer, person = json.loads(sys.argv[2])

def coordinators(r):
    asked.append([r.method, r.url.path, r.url.params.get("name"),
                  r.headers.get("authorization"), r.headers.get("x-api-key"),
                  r.content.decode()])
    return httpx.Response(status, json=answer)

async def go():
    coordinator.client = httpx.AsyncClient(transport=httpx.MockTransport(coordinators))
    return await coordinator.text_of("a&b.pdf", b"%PDF", person=person)

print("RESULT" + json.dumps([asyncio.run(go()), asked]))
"""


def text_of(status, answer, person="token"):
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            _DRIVER,
            str(UI),
            json.dumps([status, answer, person]),
        ],
        env={"PATH": "/usr/bin:/bin", "LANGGRAPH_API_KEY": "service-key"},
        capture_output=True,
        text=True,
        cwd=str(UI),
    )
    line = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    assert line, r.stderr
    return json.loads(line[0][6:])


def part(page, heading, text):
    return {"page": page, "heading": heading, "text": text}


def found(kind, *parts, cut=False, without_text=()):
    return {
        "media_type": kind,
        "parts": list(parts),
        "cut": cut,
        "without_text": list(without_text),
    }


def test_a_pdf_says_its_pages_and_what_is_missing():
    answer = found(
        "application/pdf",
        part(1, "", "Hello"),
        part(4, "", "Bye"),
        cut=True,
        without_text=[2, 3],
    )
    said, asked = text_of(200, answer)
    assert said == {
        "text": "[Page 1]\nHello\n\n[Page 4]\nBye",
        "note": "no text on page 2, 3; it is too long: the end is missing",
    }
    # As the person: their rights count, not this app's.
    assert asked == [
        ["POST", "/documents/read", "a&b.pdf", "Bearer token", None, "%PDF"]
    ]


@pytest.mark.parametrize(
    "kind, first",
    [
        ("x.presentationml.presentation", "[Slide 2: Costs]\nNone"),
        ("x.spreadsheetml.sheet", "[Costs]\nNone"),
    ],
)
def test_slides_and_sheets(kind, first):
    assert text_of(200, found(kind, part(2, "Costs", "None")))[0]["text"] == first


def test_a_scan_says_so():
    said, _ = text_of(200, found("application/pdf", without_text=[1]))
    assert said == {"error": "there is no text in it. Is it a scan?"}


def test_the_reason_reaches_the_person():
    said, _ = text_of(422, {"detail": "this PDF needs a password"})
    assert said == {"error": "this PDF needs a password"}


def test_a_refused_service_key_is_not_the_persons_fault():
    said, asked = text_of(401, {"detail": "invalid key"}, person=None)
    assert said == {"error": "it can't be read now"}
    assert asked[0][3:5] == [None, "service-key"]
