"""#555: the web interface signs people in through Keycloak.

Checked here is the app's part, with a stand-in for Keycloak and for the
Coordinator (deploy/docker/nettrades-ui/app/signin.py and sessions.py):

  - the browser gets a number and nothing else, and what is in Valkey opens
    nothing without it;
  - a code counts only in the browser that began, with the state, the nonce and
    the verifier of that sign-in;
  - the access token is renewed before its end, once, however many requests
    come at the same time, and the roles are asked again each time;
  - a person who is refused, or signs out, has no session any more;
  - a change that another site's page starts is refused.

test_keycloak_integration.py does the same with a real Keycloak.
"""

import asyncio
import base64
import hashlib
import importlib
import json
import re
import sys
import time
import types
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"
WEB = "https://nettrades.example"
ISSUER = "https://id.nettrades.example/realms/nettrades"
INSIDE = "http://keycloak:8080/realms/nettrades"
ME = {"principal_id": "prn_1", "display_name": "Ada", "roles": ["admin"]}


@pytest.fixture(scope="module")
def ui():
    pkg = types.ModuleType("ui_app")
    pkg.__path__ = [str(UI / "app")]
    sys.modules["ui_app"] = pkg
    return types.SimpleNamespace(
        sessions=importlib.import_module("ui_app.sessions"),
        signin=importlib.import_module("ui_app.signin"),
    )


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------
def session(access=300, refresh=1800, **more):
    now = time.time()
    return {
        "user": {"id": "prn_1", "name": "Ada", "roles": ["admin"], "is_admin": True},
        "access_token": "access-1",
        "access_ends": now + access,
        "refresh_token": "refresh-1",
        "refresh_ends": now + refresh,
        "id_token": "id-1",
        **more,
    }


class Keycloak:
    """renew() of a Keycloak whose refresh tokens work once."""

    def __init__(self, ui, fails=None):
        self.ui, self.fails, self.used, self.count = ui, fails, set(), 0

    async def renew(self, old):
        await asyncio.sleep(0.05)
        if self.fails:
            raise self.fails
        if old["refresh_token"] in self.used:
            raise self.ui.sessions.Ended
        self.used.add(old["refresh_token"])
        self.count += 1
        n = self.count + 1
        return {
            **old,
            "access_token": f"access-{n}",
            "refresh_token": f"refresh-{n}",
            "access_ends": time.time() + 300,
            "refresh_ends": time.time() + 1800,
        }


def test_what_is_in_valkey_opens_nothing_without_the_cookie(ui):
    async def go():
        valkey = ui.sessions.MemoryValkey()
        s = ui.sessions.Sessions(valkey, Keycloak(ui).renew)
        number = await s.begin(session())
        ((place, (_, kept)),) = valkey.kept.items()
        for secret in ("access-1", "refresh-1", "id-1", "prn_1", number):
            assert secret not in place and secret.encode() not in kept
        assert (await s.get(number))["access_token"] == "access-1"
        # The same content under another number can't be read.
        other = "x" * len(number)
        valkey.kept[ui.sessions.place_of(other)] = valkey.kept[place]
        with pytest.raises(ui.sessions.Ended):
            await s.get(other)

    asyncio.run(go())


def test_requests_at_the_same_time_renew_once_also_on_two_replicas(ui):
    async def go():
        valkey, kc = ui.sessions.MemoryValkey(), Keycloak(ui)
        a, b = (ui.sessions.Sessions(valkey, kc.renew) for _ in range(2))
        number = await a.begin(session(access=10))
        got = await asyncio.gather(*(r.get(number) for r in [a, b] * 10))
        assert {g["access_token"] for g in got} == {"access-2"}
        assert kc.count == 1 and len(valkey.kept) == 1  # no lock is left

    asyncio.run(go())


def test_a_browser_that_goes_away_does_not_lose_the_new_tokens(ui):
    async def go():
        kc = Keycloak(ui)
        s = ui.sessions.Sessions(ui.sessions.MemoryValkey(), kc.renew)
        number = await s.begin(session(access=10))
        leaving = asyncio.create_task(s.get(number))
        await asyncio.sleep(0.02)
        leaving.cancel()
        assert (await s.get(number))["access_token"] == "access-2"

    asyncio.run(go())


def test_a_session_ends_when_keycloak_says_so_but_not_when_it_is_away(ui):
    async def go():
        for fails, left, still in (
            (ui.sessions.Ended(), 40, None),
            (ui.sessions.Unavailable("x"), 40, "access-1"),
            (ui.sessions.Unavailable("x"), 1, ui.sessions.Unavailable),
        ):
            valkey = ui.sessions.MemoryValkey()
            s = ui.sessions.Sessions(valkey, Keycloak(ui, fails).renew)
            number = await s.begin(session(access=left))
            if isinstance(still, str):
                assert (await s.get(number))["access_token"] == still
            else:
                with pytest.raises(still or ui.sessions.Ended):
                    await s.get(number)
            assert bool(valkey.kept) is (still is not None)

    asyncio.run(go())


def test_what_a_page_asks_by_itself_does_not_renew(ui):
    async def go():
        kc = Keycloak(ui)
        s = ui.sessions.Sessions(ui.sessions.MemoryValkey(), kc.renew)
        number = await s.begin(session(access=10))
        assert (await s.get(number, renew=False))["access_token"] == "access-1"
        over = await s.begin(session(access=-1))
        with pytest.raises(ui.sessions.Ended):
            await s.get(over, renew=False)
        assert kc.count == 0
        # It is still there for the person who comes back.
        assert (await s.get(over))["access_token"] == "access-2"

    asyncio.run(go())


def test_a_session_has_a_last_moment_however_active_it_is(ui, monkeypatch):
    async def go():
        valkey, kc = ui.sessions.MemoryValkey(), Keycloak(ui)
        s = ui.sessions.Sessions(valkey, kc.renew)
        monkeypatch.setattr(ui.sessions, "MAX_SECONDS", 100)
        number = await s.begin(session(access=10))
        await s.get(number)
        ((until, _),) = valkey.kept.values()
        assert until - time.time() <= 100

    asyncio.run(go())


def test_valkey_that_does_not_answer_is_not_a_person_who_is_signed_out(ui):
    class Away:
        async def get(self, *_):
            raise ConnectionError("10.9.8.7")

    s = ui.sessions.Sessions(Away(), None)
    with pytest.raises(ui.sessions.Unavailable) as e:
        asyncio.run(s.get("x" * 43))
    assert "10.9.8.7" not in str(e.value)


# ---------------------------------------------------------------------------
# The way through Keycloak
# ---------------------------------------------------------------------------
def id_token(**claims):
    middle = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
    return f"x.{middle.rstrip('=')}.x"


class World:
    """Keycloak and the Coordinator, as the app sees them."""

    def __init__(self):
        self.asked, self.claims, self.me, self.answers = [], {}, (200, ME), {}
        self.question, self.token_status = {}, (200, None)
        self.link_status = 200

    def __call__(self, request):
        if request.url.path == "/identity/me":
            self.asked.append(request.headers["authorization"])
            return httpx.Response(self.me[0], json=self.me[1])
        if request.url.path == "/identity/invitations/accept":
            who = request.headers["authorization"]
            self.asked.append((who, json.loads(request.content)))
            return httpx.Response(self.link_status, json={"joined": True})
        assert str(request.url) == f"{INSIDE}/protocol/openid-connect/token"
        form = dict(parse_qsl(request.content.decode()))
        self.asked.append(form)
        status, body = self.token_status
        if status != 200:
            return httpx.Response(status, json=body)
        claims = {
            "iss": ISSUER,
            "aud": "nettrades-ui",
            "nonce": self.question.get("nonce", [""])[0],
            **self.claims,
        }
        return httpx.Response(
            200,
            json={
                "access_token": "the-access-token",
                "expires_in": 300,
                "refresh_token": "the-refresh-token",
                "refresh_expires_in": 1800,
                "id_token": id_token(**claims),
            },
        )


@pytest.fixture()
def site(ui, tmp_path):
    world = World()
    secret = tmp_path / "secret"
    secret.write_text("the-client-secret\n")
    env = {
        "NETTRADES_WEB_URL": WEB,
        "NETTRADES_OIDC_ISSUER": ISSUER,
        "NETTRADES_OIDC_INTERNAL_URL": INSIDE,
        "NETTRADES_UI_CLIENT_SECRET_FILE": str(secret),
        "LANGGRAPH_URL": "http://coordinator:8000",
    }
    cookie = ui.sessions.cookie_name(True)
    valkey = ui.sessions.MemoryValkey()
    ui.signin.configure(
        env, "s" * 40, valkey, cookie, True, transport=httpx.MockTransport(world)
    )
    app = FastAPI()
    app.include_router(ui.signin.router)

    @app.api_route("/ui/notifications/unread", methods=["GET"])
    @app.api_route("/who", methods=["GET", "POST"])
    async def who(request: Request):
        return {**request.session, "token": request.state.token}

    app.add_middleware(
        ui.sessions.SessionMiddleware,
        sessions=lambda: ui.signin.setup.sessions,
        cookie=cookie,
    )

    def browser():
        return TestClient(app, base_url=WEB, follow_redirects=False)

    return types.SimpleNamespace(
        world=world, browser=browser, valkey=valkey, cookie=cookie, secret=secret
    )


def begin(site, browser, to="/admin?tab=nodes"):
    r = browser.get("/auth/login", params={"next": to})
    assert r.status_code == 303
    site.world.question = parse_qs(urlsplit(r.headers["location"]).query)
    return r


def test_trying_the_organisations_own_sign_in(site):
    """The address that the administration gives for the test (#638)."""
    b = site.browser()
    to = b.get("/auth/login", params={"with": "entra"}).headers["location"]
    assert parse_qs(urlsplit(to).query)["kc_idp_hint"] == ["own-entra"]
    to = b.get("/auth/login").headers["location"]
    assert "kc_idp_hint" not in to
    # Only those that exist: nobody is sent elsewhere by a link.
    assert b.get("/auth/login", params={"with": "evil"}).status_code == 422
    r = b.get("http://localhost:3002/auth/login", params={"with": "google"})
    assert r.headers["location"] == f"{WEB}/auth/login?next=%2Fchat&with=google"


def come_back(site, browser, **query):
    query = {"code": "c-1", "state": site.world.question["state"][0], **query}
    return browser.get("/auth/callback", params=query)


def test_signing_in(site):
    b = site.browser()
    r = begin(site, b)
    address = r.headers["location"]
    assert address.startswith(f"{ISSUER}/protocol/openid-connect/auth?")
    q = site.world.question
    assert q["code_challenge_method"] == ["S256"] and q["response_type"] == ["code"]
    assert q["redirect_uri"] == [f"{WEB}/auth/callback"]
    flow = r.headers["set-cookie"].lower()
    for rule in ("httponly", "secure", "samesite=lax", "path=/auth", "max-age=600"):
        assert rule in flow

    r = come_back(site, b)
    assert r.status_code == 200
    # The page goes on by itself, to where the person wanted to go.
    assert 'content="0;url=/admin?tab=nodes"' in r.text
    form, bearer = site.world.asked
    assert bearer == "Bearer the-access-token"
    assert form["client_secret"] == "the-client-secret" and form["code"] == "c-1"
    challenge = hashlib.sha256(form["code_verifier"].encode()).digest()
    assert q["code_challenge"] == [
        base64.urlsafe_b64encode(challenge).rstrip(b"=").decode()
    ]
    kept = [c for c in r.headers.get_list("set-cookie") if c.startswith(site.cookie)]
    assert len(kept) == 1 and site.cookie == "__Host-nettrades"
    for rule in ("httponly", "secure", "samesite=strict", "path=/"):
        assert rule in kept[0].lower()
    for secret in ("the-access-token", "the-refresh-token", "Ada"):
        assert secret not in str(r.headers) and secret not in r.text

    who = b.get("/who").json()
    assert who == {
        "user": {"id": "prn_1", "name": "Ada", "roles": ["admin"], "is_admin": True},
        "token": "the-access-token",
    }
    # Somebody else's browser has nobody, and the code was used up.
    assert site.browser().get("/who").json() == {"token": ""}
    assert come_back(site, b).status_code == 400


def test_a_code_counts_only_in_the_browser_that_began(site):
    mine, other = site.browser(), site.browser()
    begin(site, mine)
    assert come_back(site, other).status_code == 400
    assert come_back(site, mine, state="wrong").status_code == 400
    begin(site, mine)
    assert come_back(site, mine, state="ü").status_code == 400
    begin(site, mine)
    assert come_back(site, mine, code="", error="access_denied").status_code == 400
    assert site.world.asked == [] and site.valkey.kept == {}


@pytest.mark.parametrize(
    "wrong", [{"nonce": "x"}, {"iss": "https://evil.example"}, {"aud": "other"}]
)
def test_an_identity_that_belongs_to_another_question_is_refused(site, wrong):
    b = site.browser()
    begin(site, b)
    site.world.claims = wrong
    assert come_back(site, b).status_code == 403
    assert site.valkey.kept == {}


def confirm(site, browser):
    r = browser.get("/auth/again")
    assert r.status_code == 303
    site.world.question = parse_qs(urlsplit(r.headers["location"]).query)
    return come_back(site, browser)


def test_signing_in_again_replaces_the_session(site):
    # For a step that needs a recent sign-in (#571).
    b = site.browser()
    begin(site, b)
    first = come_back(site, b)
    (old,) = [k for k in site.valkey.kept if not k.endswith(":renewing")]
    before = b.cookies.get(site.cookie)
    assert "data-again" not in first.text

    r = confirm(site, b)
    # Keycloak asks for the password, however fresh its own session is.
    assert site.world.question["prompt"] == ["login"]
    assert r.status_code == 200 and "data-again" in r.text
    assert "You can close this window" in r.text and "refresh" not in r.text
    assert "samesite=strict" in r.headers["set-cookie"].lower()
    # The old number opens nothing any more, and the new one does.
    (now,) = [k for k in site.valkey.kept if not k.endswith(":renewing")]
    assert now != old and b.cookies.get(site.cookie) != before
    assert b.get("/who").json()["user"]["id"] == "prn_1"
    thief = site.browser()
    thief.cookies.set(site.cookie, before)
    assert thief.get("/who").json() == {"token": ""}


def test_only_the_same_person_can_confirm(site):
    b = site.browser()
    begin(site, b)
    come_back(site, b)
    kept = dict(site.valkey.kept)
    site.world.me = (200, {**ME, "principal_id": "prn_2"})
    r = confirm(site, b)
    assert r.status_code == 403 and "That is another account" in r.text
    assert 'href="/auth/again"' in r.text and "data-again" not in r.text
    # Nothing has changed: the first person is still signed in.
    assert site.valkey.kept == kept
    assert b.get("/who").json()["user"]["id"] == "prn_1"


def test_a_confirmation_that_ends_without_one_can_begin_again(site):
    b = site.browser()
    begin(site, b)
    come_back(site, b)
    r = b.get("/auth/again")
    site.world.question = parse_qs(urlsplit(r.headers["location"]).query)
    r = come_back(site, b, code="", error="access_denied")
    assert r.status_code == 400 and 'href="/auth/again"' in r.text
    assert b.get("/who").json()["user"]["id"] == "prn_1"
    # Nobody is signed in: the ordinary way.
    r = site.browser().get("/auth/again")
    assert (r.status_code, r.headers["location"]) == (303, "/auth/login")


LINK = "nti_" + "k" * 43


def open_link(site, browser, link=LINK):
    r = browser.post("/auth/invited", json={"link": link})
    if r.status_code == 200:
        address = r.json()["address"]
        assert link not in address  # nor in the log of Keycloak
        site.world.question = parse_qs(urlsplit(address).query)
    return r


def test_an_invitation_link_is_used_after_the_sign_in(site):
    b = site.browser()
    r = b.get("/auth/invited")
    assert r.status_code == 200 and "/static/invited.js" in r.text
    assert r.headers["cache-control"] == "no-store"
    assert site.world.asked == [] and "set-cookie" not in r.headers
    r = open_link(site, b)
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()

    r = come_back(site, b)
    assert r.status_code == 200 and 'content="0;url=/chat"' in r.text
    _, used, who = site.world.asked
    # First the link, then who it is: they are nobody here before.
    assert used == ("Bearer the-access-token", {"link": LINK})
    assert who == "Bearer the-access-token"
    assert b.get("/who").json()["user"]["id"] == "prn_1"
    assert LINK not in r.text and LINK not in str(site.valkey.kept)

    # An ordinary sign-in uses none.
    site.world.asked.clear()
    other = site.browser()
    begin(site, other)
    come_back(site, other)
    assert len(site.world.asked) == 2


def test_a_link_that_does_not_work_any_more_is_said_so(site):
    b = site.browser()
    for bad in ("", "nti_short", LINK + "/x"):
        assert open_link(site, b, bad).status_code == 422
    open_link(site, b)
    site.world.link_status = 403
    r = come_back(site, b)
    assert r.status_code == 403 and "This link does not work any more" in r.text
    assert 'href="/auth/logout"' in r.text and site.valkey.kept == {}
    assert b.get("/who").json() == {"token": ""}


def test_a_link_survives_a_sign_in_that_did_not_finish(site):
    b = site.browser()
    open_link(site, b)
    r = come_back(site, b, code="", error="access_denied")
    assert r.status_code == 400 and "Open the link of your invitation again" in r.text
    # "Try again" would begin a sign-in without the link.
    assert "/auth/login" not in r.text and site.world.asked == []
    open_link(site, b)
    site.world.link_status = 503
    r = come_back(site, b)
    assert r.status_code == 503 and "Open the link of your invitation again" in r.text
    assert site.valkey.kept == {}


def test_a_person_without_an_invitation_is_told_so(site):
    b = site.browser()
    begin(site, b)
    site.world.me = (403, {"detail": "not invited"})
    r = come_back(site, b)
    assert r.status_code == 403 and "Ask an administrator" in r.text
    assert 'href="/auth/logout"' in r.text  # to use another account
    assert b.get("/who").json() == {"token": ""}


def test_who_has_to_use_the_organisations_own_sign_in_is_told_so(site):
    b = site.browser()
    begin(site, b)
    site.world.me = (403, {"detail": "Use the sign-in of your organisation"})
    r = come_back(site, b)
    assert r.status_code == 403 and "the button of your organisation" in r.text
    assert "not invited" not in r.text and 'href="/auth/logout"' in r.text
    assert b.get("/who").json() == {"token": ""}


def test_who_has_asked_to_join_is_told_so(site):
    b = site.browser()
    begin(site, b)
    detail = "Your request to join waits for an administrator"
    site.world.me = (403, {"detail": detail})
    r = come_back(site, b)
    assert r.status_code == 403 and "when they have approved it" in r.text
    assert "not invited" not in r.text and 'href="/auth/logout"' in r.text
    assert b.get("/who").json() == {"token": ""}


def test_when_keycloak_is_away_or_not_set_up_the_page_says_so(site):
    b = site.browser()
    begin(site, b)
    site.world.token_status = (500, {})
    assert come_back(site, b).status_code == 503
    begin(site, b)
    site.world.token_status = (401, {"error": "unauthorized_client"})
    r = come_back(site, b)
    assert r.status_code == 503 and "unauthorized_client" not in r.text
    site.secret.unlink()
    r = b.get("/auth/login")
    assert r.status_code == 503 and "init-keycloak.sh" in r.text


def test_a_role_that_was_taken_away_is_gone_at_the_next_renewal(site, monkeypatch, ui):
    b = site.browser()
    begin(site, b)
    come_back(site, b)
    site.world.me = (200, {**ME, "roles": ["member"]})
    monkeypatch.setattr(ui.sessions, "RENEW_BEFORE", 301)
    user = b.get("/who").json()["user"]
    assert user["roles"] == ["member"] and user["is_admin"] is False
    assert site.world.asked[-2]["grant_type"] == "refresh_token"
    # And an account that was closed is signed out.
    site.world.me = (403, {})
    assert b.get("/who").json() == {"token": ""}
    assert site.valkey.kept == {}


def test_a_page_that_is_left_open_keeps_nobody_signed_in(site, ui, monkeypatch):
    b = site.browser()
    begin(site, b)
    come_back(site, b)
    before = len(site.world.asked)
    monkeypatch.setattr(ui.sessions, "RENEW_BEFORE", 301)
    unread = "/ui/notifications/unread"
    assert b.get(f"{unread}?idle=true").json()["token"] == "the-access-token"
    assert len(site.world.asked) == before  # Keycloak wasn't asked
    # Somebody who uses the page stays signed in, as on every other request.
    for path in (unread, f"{unread}?idle=true&x=1", "/who?idle=true"):
        before = len(site.world.asked)
        assert b.get(path).json()["token"]
        assert len(site.world.asked) > before, path


def test_signing_out_ends_the_session_here_and_in_keycloak(site):
    b = site.browser()
    begin(site, b)
    come_back(site, b)
    number = b.cookies[site.cookie]
    r = b.get("/auth/logout")
    where = urlsplit(r.headers["location"])
    assert f"{where.scheme}://{where.netloc}{where.path}" == (
        f"{ISSUER}/protocol/openid-connect/logout"
    )
    q = parse_qs(where.query)
    assert q["post_logout_redirect_uri"] == [f"{WEB}/auth/signed-out"]
    assert "id_token_hint" in q
    assert site.valkey.kept == {} and site.cookie not in b.cookies
    # A copy of the cookie is worth nothing now.
    copy = site.browser()
    r = copy.get("/who", headers={"cookie": f"{site.cookie}={number}"})
    assert r.json() == {"token": ""}


def test_signing_in_happens_at_the_one_address(site):
    b = site.browser()
    r = b.get("http://localhost:3002/auth/login?next=/admin")
    assert r.headers["location"] == f"{WEB}/auth/login?next=%2Fadmin"
    r = b.get("/auth/login", params={"next": "//evil.example"})
    assert r.headers["location"].startswith(ISSUER)
    site.world.question = parse_qs(urlsplit(r.headers["location"]).query)
    assert re.search(r'content="0;url=/chat"', come_back(site, b).text)


@pytest.mark.parametrize("start, code", [
    ("cross-site", 403), ("same-site", 403), ("same-origin", 200), (None, 200),
])  # fmt: skip
def test_a_change_that_another_sites_page_starts_is_refused(site, start, code):
    headers = {"sec-fetch-site": start} if start else {}
    assert site.browser().post("/who", headers=headers).status_code == code
    # Following a link from there is fine.
    assert site.browser().get("/who", headers=headers).status_code == 200
