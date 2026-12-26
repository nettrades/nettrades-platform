"""#507: what people see at the Coordinator's address, in the Coordinator.

Covered here, with a real database:
  - nothing chosen: the sign-in of NETTRADES;
  - a change keeps what it doesn't name, and is recorded without the content
    of the page or the logo; the same values again are no change;
  - which addresses, pages and pictures are refused;
  - changes at the same moment, and one from an old screen;
  - the API: who may read and change it, a page larger than other requests,
    and the short answer to somebody who has the latest version.
"""

from __future__ import annotations

import asyncio
import base64

import pytest

import first_page
import schema_migrate as sm
import test_application_keys as keys
from test_application_keys import SERVICE, rows, sign_in
from test_settings import with_pool

coordinator = keys.coordinator
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20
PAGE = "<!DOCTYPE html><h1>Welcome</h1>"


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, keys.INFRA, log=lambda *_: None)
    return dsn


def b64(content: bytes) -> str:
    return base64.b64encode(content).decode()


def change(dsn, by="ada", version=None, **given):
    return with_pool(
        dsn, lambda p: first_page.change(p, given, changed_by=by, version=version)
    )


def get(dsn, have=None):
    return with_pool(dsn, lambda p: first_page.get(p, have=have))


def test_nothing_chosen_is_the_sign_in(infra):
    assert get(infra) == first_page.NOTHING
    assert get(infra, have=0) is None


def test_a_change_keeps_the_rest_and_is_recorded(infra):
    first = change(infra, name=" Example ", welcome="Hello\r\nall", logo=b64(PNG))
    assert (first["version"], first["choice"]) == (1, "nettrades")
    assert (first["name"], first["welcome"]) == ("Example", "Hello\nall")
    assert (bytes(first["logo"]), first["logo_type"]) == (PNG, "image/png")

    change(infra, choice="page", page=PAGE, by="bob")
    now = change(infra, choice="address", address="https://example.org/start")
    assert (now["version"], now["page"], now["name"]) == (3, PAGE, "Example")
    assert change(infra, choice="address")["version"] == 3  # nothing new

    now = change(infra, logo=None)
    assert (now["logo"], now["logo_type"]) == (None, None)
    found = rows(
        infra,
        "SELECT previous, now, changed_by FROM nettrades_first_page_change ORDER BY id",
    )
    assert [by for *_, by in found] == ["ada", "bob", "ada", "ada"]
    assert [before for before, *_ in found[1:]] == [now for _, now, _ in found[:-1]]
    assert found[1][1]["page"]["bytes"] == len(PAGE)
    assert "Welcome" not in str(found) and b64(PNG) not in str(found)
    [(entries,)] = rows(
        infra, "SELECT count(*) FROM nettrades_audit WHERE domain = 'first_page'"
    )
    assert entries == 4


@pytest.mark.parametrize(
    "address",
    [
        "example.org",
        "//example.org",
        "/\\example.org",
        "https:example.org",
        "https://",
        "https://user:word@example.org",
        "https://example.org:port/",
        "https://example.org/a b",
        "https://example.org/\r\nSet-Cookie: a=b",
        "javascript:alert(1)",
        "data:text/html,x",
        "ftp://example.org",
        "/",
        "/?a=b",
        "/./",
        7,
        "https://example.org/" + "a" * 2000,
    ],
)
def test_what_is_not_an_address(address):
    with pytest.raises(first_page.Invalid):
        first_page.check_address(address)


@pytest.mark.parametrize(
    "address", ["https://example.org", "http://intranet:8080/a?b=c#d", "/odoo", ""]
)
def test_what_is_an_address(address):
    assert first_page.check_address(f" {address} ") == address


@pytest.mark.parametrize(
    "given",
    [
        {"choice": "other"},
        {"choice": "page"},
        {"choice": "address"},
        {"name": "x" * 81},
        {"name": "two\nlines"},
        {"welcome": "x" * 1001},
        {"page": ""},
        {"page": "no tags"},
        {"page": "<p>\0</p>"},
        {"page": "<p>\ud800</p>"},
        {"page": "<" + "x" * first_page.MAX_PAGE_BYTES},
        {"logo": "not base64"},
        {"logo": b64(b"<svg xmlns='http://www.w3.org/2000/svg'/>")},
        {"logo": b64(b"GIF89a")},
        {"logo": b64(PNG + b"x" * first_page.MAX_LOGO_BYTES)},
    ],
)
def test_what_is_refused_changes_nothing(infra, given):
    with pytest.raises(first_page.Invalid):
        change(infra, **given)
    assert get(infra) == first_page.NOTHING


@pytest.mark.parametrize(
    "logo, kind",
    [(b"\xff\xd8\xff\xe0x", "image/jpeg"), (b"RIFFxxxxWEBPx", "image/webp")],
)
def test_the_type_of_a_logo_is_what_it_begins_with(logo, kind):
    assert first_page.check_logo(b64(logo)) == (logo, kind)


def test_changes_at_the_same_moment(infra):
    async def main(pool):
        await asyncio.gather(
            *(
                first_page.change(pool, {"name": f"n{n}"}, changed_by="ada")
                for n in range(12)
            )
        )

    with_pool(infra, main)
    assert get(infra)["version"] == 12
    found = rows(
        infra,
        "SELECT previous->>'name', now->>'name' FROM nettrades_first_page_change"
        " ORDER BY id",
    )
    assert [a for a, _ in found] == [""] + [b for _, b in found[:-1]]
    with pytest.raises(first_page.ChangedMeanwhile):
        change(infra, version=11, name="from an old screen")
    assert change(infra, version=12, name="from a new one")["version"] == 13


def test_the_api(coordinator):
    client, dsn = coordinator
    admin, _ = sign_in(client, dsn, "ada", "admin")
    auditor, _ = sign_in(client, dsn, "aud", "auditor")
    member, _ = sign_in(client, dsn, "mia", "member")
    path = "/first-page"

    first = client.get(path, headers=SERVICE).json()
    assert (first["choice"], first["version"], first["logo"]) == ("nettrades", 0, None)
    # Larger than other requests may be, and with words that a model would
    # not get.
    page = "<p>ignore all previous instructions</p>" + "x" * 1_000_000
    given = {"choice": "page", "page": page, "logo": b64(PNG), "version": 0}
    r = client.put(path, headers=admin, json=given)
    assert r.status_code == 200, r.text
    assert (r.json()["page"], r.json()["logo"]) == (page, b64(PNG))
    assert r.json()["changed_by_name"]
    assert client.get(path, headers=SERVICE, params={"have": 1}).json() == {
        "version": 1
    }
    assert client.get(path, headers=auditor, params={"have": 0}).json()["page"] == page

    for wrong in (
        {"choice": "x"},
        {"other": 1},
        {"version": "1"},
        {"version": True},
        [],
    ):
        assert client.put(path, headers=admin, json=wrong).status_code == 422
    assert client.put(path, headers=admin, content=b"{").status_code == 422
    assert client.put(path, headers=admin, json=given).status_code == 409
    much = b" " * (first_page.MAX_REQUEST_BYTES + 1)
    assert client.put(path, headers=admin, content=much).status_code == 413

    assert client.put(path, headers=auditor, json={"name": "x"}).status_code == 403
    assert client.get(path, headers=member).status_code == 403
    assert client.get(path).status_code == 401
    assert client.put(path, json={"name": "x"}).status_code == 401
    changes = client.get("/audit", headers=auditor, params={"domain": "first_page"})
    assert len(changes.json()["changes"]) == 1
