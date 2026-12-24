"""The Keycloak admin client waits while Keycloak is still starting.

Keycloak's readiness check can say UP a moment before its token endpoint
answers: until then it returns 503. The installer's first sign-in then
waits and tries again, for a bounded time, instead of failing set-up. A
refusal (401) is final at once.
"""

import httpx
import pytest

from identity import keycloak_admin
from identity.keycloak_admin import KeycloakAdmin, KeycloakError


def _admin(answers, **kw):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        status = answers.pop(0) if answers else 200
        if isinstance(status, Exception):
            raise status
        body = {"access_token": "t"} if status == 200 else {}
        return httpx.Response(status, json=body)

    a = KeycloakAdmin(
        "http://keycloak:8080",
        "admin",
        "pw",
        transport=httpx.MockTransport(handler),
        log=lambda *_: None,
        **kw,
    )
    return a, calls


@pytest.fixture(autouse=True)
def no_real_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(keycloak_admin.time, "sleep", slept.append)
    return slept


def test_sign_in_waits_while_keycloak_is_starting(no_real_sleep):
    a, calls = _admin(
        [503, 503, httpx.ConnectError("starting"), 502, 200], start_wait=120
    )
    a._login()
    assert a._token == "t"
    assert len(calls) == 5 and len(no_real_sleep) == 4


def test_a_refusal_is_final_at_once(no_real_sleep):
    a, calls = _admin([401], start_wait=120)
    with pytest.raises(KeycloakError, match=r"refused \(401\)"):
        a._login()
    assert len(calls) == 1 and no_real_sleep == []


def test_the_wait_is_bounded(monkeypatch, no_real_sleep):
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(keycloak_admin.time, "monotonic", lambda: next(clock))
    a, calls = _admin([503] * 1000, start_wait=60)
    with pytest.raises(KeycloakError, match=r"still starting"):
        a._login()
    assert 5 <= len(calls) <= 20
