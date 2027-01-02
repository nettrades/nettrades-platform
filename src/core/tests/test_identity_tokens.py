"""#261: Keycloak access tokens are checked offline (ADR-034 decision 5).

identity/tokens.py validates a token against the realm's signing keys, which
it fetches once and caches. It never calls Keycloak per request: an unknown
key ID fetches the keys again at most once a minute.

Covered here, with locally generated keys and a fake JWKS endpoint:
  - a valid RS256 or ES256 token is accepted and its claims returned;
  - wrong issuer, wrong audience, expired, not yet valid, missing sub, a
    typ other than Bearer, alg=none, HS256 (even signed with the public
    key), a token signed by another key, and an unknown key ID are refused;
  - the keys are fetched once for many tokens, and an unknown key ID fetches
    them again only after the minimum interval;
  - an unreachable JWKS endpoint refuses the token (fail closed).
"""

from __future__ import annotations

import asyncio
import base64
import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from identity import tokens

ISSUER = "https://id.coordinator.example/realms/nettrades"
AUDIENCE = "nettrades-api"
JWKS_URL = ISSUER + "/protocol/openid-connect/certs"


def rsa_key(kid):
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(k.public_key()))
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return k, jwk


def ec_key(kid):
    k = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(k.public_key()))
    jwk.update({"kid": kid, "use": "sig", "alg": "ES256"})
    return k, jwk


RSA_PRIV, RSA_JWK = rsa_key("rsa-1")
EC_PRIV, EC_JWK = ec_key("ec-1")
OTHER_PRIV, _ = rsa_key("rsa-1")  # same kid, different key


class FakeJWKS:
    def __init__(self, keys):
        self.keys = keys
        self.calls = 0
        self.down = False

    def __call__(self, request):
        self.calls += 1
        if self.down:
            raise httpx.ConnectError("down")
        assert str(request.url) == JWKS_URL
        return httpx.Response(200, json={"keys": self.keys})


def claims(**over):
    now = int(time.time())
    c = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "kc-sub-1",
        "typ": "Bearer",
        "iat": now,
        "nbf": now - 1,
        "exp": now + 300,
        "email": "ada@example.org",
    }
    c.update(over)
    return {k: v for k, v in c.items() if v is not None}


def sign(c, key=RSA_PRIV, alg="RS256", kid="rsa-1"):
    return jwt.encode(c, key, algorithm=alg, headers={"kid": kid})


def verifier(fake, **kw):
    return tokens.TokenVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        jwks_url=JWKS_URL,
        transport=httpx.MockTransport(fake),
        **kw,
    )


def verify(v, token):
    return asyncio.run(v.verify(token))


def test_valid_rs256_and_es256_tokens_are_accepted():
    fake = FakeJWKS([RSA_JWK, EC_JWK])
    v = verifier(fake)
    c = verify(v, sign(claims()))
    assert c["sub"] == "kc-sub-1" and c["iss"] == ISSUER
    c = verify(v, sign(claims(sub="kc-sub-2"), key=EC_PRIV, alg="ES256", kid="ec-1"))
    assert c["sub"] == "kc-sub-2"


@pytest.mark.parametrize(
    "bad",
    [
        {"iss": "https://evil.example/realms/nettrades"},
        {"aud": "another-service"},
        {"exp": lambda now: now - 120},
        {"nbf": lambda now: now + 600},
        {"sub": None},
        {"typ": "ID"},
        {"typ": None},
        {"exp": None},
    ],
)
def test_bad_claims_are_refused(bad):
    # The times count from now, and not from when pytest collected the tests: in a
    # long run that can be more than the ten minutes.
    now = int(time.time())
    bad = {claim: v(now) if callable(v) else v for claim, v in bad.items()}
    v = verifier(FakeJWKS([RSA_JWK]))
    with pytest.raises(tokens.TokenError):
        verify(v, sign(claims(**bad)))


def test_alg_none_is_refused():
    v = verifier(FakeJWKS([RSA_JWK]))
    header = base64.urlsafe_b64encode(b'{"alg":"none","kid":"rsa-1"}').rstrip(b"=")
    body = base64.urlsafe_b64encode(json.dumps(claims()).encode()).rstrip(b"=")
    with pytest.raises(tokens.TokenError):
        verify(v, (header + b"." + body + b".").decode())


def test_hs256_signed_with_the_public_key_is_refused():
    v = verifier(FakeJWKS([RSA_JWK]))
    header = base64.urlsafe_b64encode(
        b'{"alg":"HS256","kid":"rsa-1","typ":"JWT"}'
    ).rstrip(b"=")
    body = base64.urlsafe_b64encode(json.dumps(claims()).encode()).rstrip(b"=")
    import hashlib
    import hmac

    secret = json.dumps(RSA_JWK).encode()
    sig = base64.urlsafe_b64encode(
        hmac.new(secret, header + b"." + body, hashlib.sha256).digest()
    ).rstrip(b"=")
    with pytest.raises(tokens.TokenError):
        verify(v, (header + b"." + body + b"." + sig).decode())


def test_a_token_signed_by_another_key_is_refused():
    v = verifier(FakeJWKS([RSA_JWK]))
    with pytest.raises(tokens.TokenError):
        verify(v, sign(claims(), key=OTHER_PRIV))


def test_garbage_is_refused():
    v = verifier(FakeJWKS([RSA_JWK]))
    for t in ("", "abc", "a.b.c", "x" * 20000):
        with pytest.raises(tokens.TokenError):
            verify(v, t)


def test_keys_are_fetched_once_and_unknown_kids_refetch_at_most_once_a_minute():
    fake = FakeJWKS([RSA_JWK])
    now = [1000.0]
    v = verifier(fake, clock=lambda: now[0])
    for _ in range(20):
        verify(v, sign(claims()))
    assert fake.calls == 1
    # An unknown kid: one refetch, then refused without another until 60 s pass.
    with pytest.raises(tokens.TokenError):
        verify(v, sign(claims(), key=EC_PRIV, alg="ES256", kid="ec-1"))
    assert fake.calls == 2
    with pytest.raises(tokens.TokenError):
        verify(v, sign(claims(), key=EC_PRIV, alg="ES256", kid="ec-1"))
    assert fake.calls == 2
    # Keycloak rotated its keys; after the interval the new key is picked up.
    fake.keys = [RSA_JWK, EC_JWK]
    now[0] += 61
    verify(v, sign(claims(), key=EC_PRIV, alg="ES256", kid="ec-1"))
    assert fake.calls == 3


def test_an_unreachable_jwks_endpoint_refuses_the_token():
    fake = FakeJWKS([RSA_JWK])
    fake.down = True
    v = verifier(fake)
    with pytest.raises(tokens.TokenError):
        verify(v, sign(claims()))


def test_looks_like_a_jwt():
    assert tokens.looks_like_jwt(sign(claims()))
    assert not tokens.looks_like_jwt("svc-" + "k" * 40)
    assert not tokens.looks_like_jwt(None)


def test_from_env_needs_both_settings(monkeypatch):
    monkeypatch.delenv("NETTRADES_OIDC_ISSUER", raising=False)
    assert tokens.TokenVerifier.from_env() is None
    monkeypatch.setenv("NETTRADES_OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("NETTRADES_OIDC_AUDIENCE", AUDIENCE)
    v = tokens.TokenVerifier.from_env()
    assert v.jwks_url == JWKS_URL
    monkeypatch.setenv("NETTRADES_OIDC_ISSUER", "http://plain.example/realms/x")
    with pytest.raises(ValueError):
        tokens.TokenVerifier.from_env()
