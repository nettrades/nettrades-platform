"""#637: what the API can do, on a page that needs nothing from outside."""

from __future__ import annotations

import pytest

import test_application_keys as keys
from test_application_keys import SERVICE, sign_in
from test_ui_experts import run, step

coordinator = keys.coordinator
SETTING = "/settings/api.description_for_everybody"


def test_who_may_read_it_is_a_setting(coordinator):
    client, dsn = coordinator
    who = {r: sign_in(client, dsn, r, r)[0] for r in ("admin", "auditor", "member")}

    def read(headers):
        return client.get("/openapi.json", headers=headers).status_code

    assert [read(who[r]) for r in ("admin", "auditor", "member")] == [200, 200, 403]
    assert read(SERVICE) == 200
    assert read({}) == 401 and read({"X-API-Key": "wrong"}) == 401
    assert client.put(SETTING, headers=who["admin"], json={"value": 1}).is_success
    assert read(who["member"]) == 200
    assert client.put(SETTING, headers=who["admin"], json={"value": None}).is_success
    assert read(who["member"]) == 403


def test_it_describes_this_version_and_names_no_other_site(coordinator):
    client, _dsn = coordinator
    answer = client.get("/openapi.json", headers=SERVICE)
    found = answer.json()
    assert found == client.app.openapi()
    assert "/v1/chat/completions" in found["paths"]
    # Pages that would load something from another site aren't there.
    for path in ("/docs", "/redoc", "/docs/oauth2-redirect"):
        assert client.get(path, headers=SERVICE).status_code == 404


def test_the_page_asks_as_the_person_and_for_nothing_else():
    (page, description), asked = run(
        step("GET", "/developer"), step("GET", "/ui/api-description")
    )
    assert page[0] == 200 and "/static/api-docs.js" in page[2]
    assert description[0] == 200
    ((method, url, headers, _),) = asked
    assert (method, url) == ("GET", "http://coordinator:8000/openapi.json")
    assert headers["authorization"] == "Bearer token-of-prn_mia"


@pytest.mark.parametrize("path", ["/developer", "/ui/api-description"])
def test_without_a_sign_in_nothing_is_asked(path):
    out, asked = run(step("GET", path, user=None))
    assert out[0][0] in (303, 401) and asked == []
