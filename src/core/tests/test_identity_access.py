"""#261: administration routes accept a Keycloak access token or the service key.

The real app, its lifespan run against fresh databases, with a token
verifier whose JWKS comes from a fake endpoint (tokens are signed with a
locally generated key).

Covered here:
  - GET /node-policy answers 200 to an invited operator; PUT /node-policy
    answers 403 to the operator and 200 to an admin, and the change record
    names the admin's principal ID;
  - PUT /operational-mode names the admin who changed the mode;
  - a token is refused (401) on a route that does not declare
    require_principal, even when it is valid;
  - not invited -> 403; disabled -> 401; a bad signature -> 401;
  - the service key keeps working on the converted routes;
  - many requests fetch the JWKS once (no call to Keycloak per request);
  - one sign-in event per Keycloak session;
  - the exact list of routes that accept sign-in, so it cannot grow by
    accident;
  - /identity/me and the invitations API.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import schema_migrate as sm
import tenancy
from identity import access, principals, tokens

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)
KEY = "test-service-key-0123456789"
ISSUER = "https://id.coordinator.example/realms/nettrades"
AUDIENCE = "nettrades-api"

_PRIV = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_PRIV.public_key()))
_JWK.update({"kid": "k1", "use": "sig", "alg": "RS256"})


class FakeJWKS:
    calls = 0

    def __call__(self, request):
        FakeJWKS.calls += 1
        return httpx.Response(200, json={"keys": [_JWK]})


def token(sub, email=None, sid="s1", key=_PRIV, **extra):
    now = int(time.time())
    c = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": sub,
        "typ": "Bearer",
        "sid": sid,
        "iat": now,
        "auth_time": now,
        "exp": now + 300,
        "email": email or f"{sub}@example.org",
        "email_verified": True,
        "name": sub,
    }
    c.update(extra)
    return jwt.encode(c, key, algorithm="RS256", headers={"kid": "k1"})


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def with_pool(dsn, fn):
    from psycopg_pool import AsyncConnectionPool

    async def main():
        pool = AsyncConnectionPool(dsn, min_size=1, max_size=2, open=False)
        await pool.open()
        try:
            return await fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def invite(dsn, sub, role):
    return with_pool(
        dsn,
        lambda pool: principals.create_invitation(
            pool, f"{sub}@example.org", role, invited_by="test"
        ),
    )


def rows(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, args).fetchall()


@pytest.fixture
def coordinator(monkeypatch, pg_database):
    infra, ckpt = pg_database(), pg_database()
    sm.migrate(infra, INFRA, log=lambda *_: None)
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", ckpt)
    monkeypatch.setenv("ODOO_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ODOO_PROXY_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LANGGRAPH_API_KEY", KEY)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    monkeypatch.delenv("NETTRADES_OIDC_ISSUER", raising=False)
    monkeypatch.setattr(access, "_recorder", access._Recorder())
    import app as app_module

    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        FakeJWKS.calls = 0
        app_module.app.state.token_verifier = tokens.TokenVerifier(
            issuer=ISSUER, audience=AUDIENCE, transport=httpx.MockTransport(FakeJWKS())
        )
        yield client, infra
        app_module.app.state.token_verifier = None


def _policy_body(client, headers):
    body = client.get("/node-policy", headers=headers).json()
    return {
        "api_formats": body["api_formats"],
        "mode_lapse_seconds": body["mode_lapse_seconds"],
        "model_source": body["model_source"],
    }


def test_roles_decide_what_a_signed_in_principal_may_do(coordinator):
    client, infra = coordinator
    invite(infra, "olga", "operator")
    invite(infra, "adam", "admin")
    op, admin = bearer(token("olga")), bearer(token("adam"))

    r = client.get("/node-policy", headers=op)
    assert r.status_code == 200, r.text
    body = _policy_body(client, op)
    assert client.put("/node-policy", headers=op, json=body).status_code == 403
    r = client.put("/node-policy", headers=admin, json=body)
    assert r.status_code == 200, r.text
    (adam,) = rows(
        infra,
        "SELECT p.principal_id FROM nettrades_principal p WHERE p.display_name = 'adam'",
    )[0]
    assert r.json()["changed_by"] == adam


def test_the_mode_names_the_person_who_changed_it(coordinator):
    client, infra = coordinator
    invite(infra, "olga", "operator")
    invite(infra, "adam", "admin")
    op, admin = bearer(token("olga")), bearer(token("adam"))

    def switch(headers, **more):
        return client.put(
            "/operational-mode", headers={**headers, **more}, json={"mode": "hybrid"}
        )

    assert switch(op).status_code == 403
    # Only a service with the service key speaks for someone else.
    assert switch(admin, **{"X-NETTRADES-On-Behalf-Of": "olga"}).status_code == 403
    r = switch(admin)
    assert r.status_code == 200, r.text
    assert r.json()["changed_by"].startswith("prn_")
    assert r.json()["changed_by_name"] == "adam"
    seen = client.get("/operational-mode", headers=op).json()
    assert (seen["mode"], seen["changed_by_name"]) == ("hybrid", "adam")


def test_a_token_is_refused_on_routes_that_do_not_accept_sign_in(coordinator):
    client, infra = coordinator
    invite(infra, "adam", "owner")
    t = bearer(token("adam"))
    assert client.get("/node-policy", headers=t).status_code == 200
    for method, path in [
        ("GET", "/nodes/1/health"),
        ("GET", "/assistants"),
        ("GET", "/cluster/1"),
    ]:
        r = client.request(method, path, headers=t, json={})
        assert r.status_code == 401, (method, path, r.status_code)


def test_the_computers_and_the_answers_are_shown_to_who_may_look(coordinator):
    client, infra = coordinator
    for sub, role, status in (("olga", "operator", 200), ("mia", "member", 403)):
        invite(infra, sub, role)
        for path in ("/nodes", "/routing/events"):
            r = client.get(path, headers=bearer(token(sub)))
            assert r.status_code == status, (sub, path, r.text)


def test_a_program_finds_out_where_to_sign_in(coordinator, monkeypatch):
    client, _ = coordinator
    path = "/.well-known/oauth-protected-resource"
    monkeypatch.setenv("NETTRADES_WEB_URL", "https://ai.example.org/")
    monkeypatch.setenv("NETTRADES_OIDC_ISSUER", ISSUER)
    assert client.get(path).json() == {
        "resource": "https://ai.example.org/api",
        "authorization_servers": [ISSUER],
        "bearer_methods_supported": ["header"],
        "resource_name": "NETTRADES Coordinator",
    }
    assert client.post(path).status_code in (401, 405)
    monkeypatch.delenv("NETTRADES_OIDC_ISSUER")
    assert client.get(path).status_code == 404


def test_refusals(coordinator):
    client, infra = coordinator
    assert (
        client.get("/node-policy", headers=bearer(token("nobody"))).status_code == 403
    )
    invite(infra, "dora", "admin")
    assert client.get("/node-policy", headers=bearer(token("dora"))).status_code == 200
    (pid,) = rows(infra, "SELECT principal_id FROM nettrades_principal")[0]
    with_pool(
        infra,
        lambda pool: tenancy.disable_principal(
            pool, pid, reason="left", changed_by="test"
        ),
    )
    r = client.get("/node-policy", headers=bearer(token("dora")))
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    r = client.get("/node-policy", headers=bearer(token("dora", key=_OTHER)))
    assert r.status_code == 401
    outcomes = [
        r[0]
        for r in rows(infra, "SELECT outcome FROM nettrades_signin_event ORDER BY id")
    ]
    assert outcomes == ["refused", "first_signin", "refused", "refused"]


def test_the_service_key_still_works(coordinator):
    client, _ = coordinator
    for h in ({"X-API-Key": KEY}, bearer(KEY)):
        assert client.get("/node-policy", headers=h).status_code == 200
        body = _policy_body(client, h)
        r = client.put("/node-policy", headers=h, json=body)
        assert r.status_code == 200 and r.json()["changed_by"] == "service"
    assert (
        client.get(
            "/node-policy", headers={"X-API-Key": "wrong-key-123456789"}
        ).status_code
        == 401
    )
    assert client.get("/node-policy").status_code == 401


def test_keys_fetched_once_and_one_event_per_session(coordinator):
    client, infra = coordinator
    invite(infra, "olga", "operator")
    for _ in range(10):
        assert (
            client.get("/node-policy", headers=bearer(token("olga"))).status_code == 200
        )
    assert (
        client.get("/node-policy", headers=bearer(token("olga", sid="s2"))).status_code
        == 200
    )
    assert FakeJWKS.calls == 1
    outcomes = [
        r[0]
        for r in rows(infra, "SELECT outcome FROM nettrades_signin_event ORDER BY id")
    ]
    assert outcomes == ["first_signin", "signed_in"]


def test_the_routes_that_accept_sign_in_are_exactly_these():
    import app as app_module

    got = sorted(
        (sorted(r.methods)[0], r.path)
        for r in access.every_route(app_module.app.routes)
        if access.accepts_signin(r)
    )
    assert got == sorted(
        [
            ("POST", "/v1/chat/completions"),
            ("POST", "/v1/messages"),
            ("POST", "/v1/messages/count_tokens"),
            ("POST", "/v1/responses"),
            ("GET", "/v1/models"),
            # with a token of another audience
            ("POST", "/mcp"),
            ("DELETE", "/mcp"),
            ("POST", "/runs"),
            ("GET", "/nodes"),
            ("GET", "/routing/events"),
            ("GET", "/identity/me"),
            # with a token of another audience
            ("GET", "/identity/applications/grafana"),
            ("GET", "/identity/people"),
            ("GET", "/identity/people/{principal_id}/erasure"),
            ("GET", "/identity/invitations"),
            ("POST", "/identity/invitations"),
            ("DELETE", "/identity/invitations/{invitation_id}"),
            ("POST", "/identity/invitations/{invitation_id}/password"),
            ("POST", "/identity/invitations/{invitation_id}/link"),
            ("POST", "/identity/invitations/{invitation_id}/mail"),
            # somebody who is not known here yet, with the link they were given
            ("POST", "/identity/invitations/accept"),
            ("PUT", "/identity/people/{principal_id}/roles"),
            ("GET", "/working-hours"),
            ("PUT", "/working-hours"),
            ("GET", "/working-hours/holidays"),
            ("GET", "/working-hours/holidays/{country}"),
            ("GET", "/workspaces"),
            ("POST", "/workspaces"),
            ("PUT", "/workspaces/{workspace_id}"),
            ("POST", "/workspaces/{workspace_id}/{action}"),
            ("PUT", "/workspaces/{workspace_id}/memory"),
            ("GET", "/workspaces/{workspace_id}/members"),
            ("GET", "/workspaces/{workspace_id}/candidates"),
            ("PUT", "/workspaces/{workspace_id}/members/{principal_id}"),
            ("DELETE", "/workspaces/{workspace_id}/members/{principal_id}"),
            ("GET", "/groups"),
            ("POST", "/groups"),
            ("PUT", "/groups/{group_id}"),
            ("DELETE", "/groups/{group_id}"),
            ("GET", "/groups/{group_id}/people"),
            ("PUT", "/groups/{group_id}/workspaces/{workspace_id}"),
            ("DELETE", "/groups/{group_id}/workspaces/{workspace_id}"),
            ("GET", "/identity/people/{principal_id}/access"),
            ("PUT", "/identity/people/{principal_id}/groups"),
            ("POST", "/identity/people/{principal_id}/disable"),
            ("POST", "/identity/people/{principal_id}/enable"),
            ("POST", "/identity/people/{principal_id}/password"),
            ("POST", "/identity/people/{principal_id}/erasure"),
            ("GET", "/recovery-kit"),
            ("GET", "/audit"),
            # Whether the record is as it was written (#621).
            ("GET", "/audit/check"),
            ("POST", "/audit/check"),
            ("POST", "/audit/explain"),
            ("GET", "/audit/export"),
            ("POST", "/documents/read"),
            ("POST", "/documents/search"),
            ("GET", "/documents"),
            ("GET", "/documents/{file_id}"),
            ("POST", "/files"),
            ("GET", "/files"),
            ("GET", "/files/{file_id}"),
            ("GET", "/files/{file_id}/content"),
            ("DELETE", "/files/{file_id}"),
            # A person's own conversations (#643).
            ("GET", "/conversations"),
            ("POST", "/conversations"),
            ("DELETE", "/conversations"),
            ("GET", "/conversations/search"),
            ("GET", "/conversations/download"),
            ("GET", "/conversations/rules"),
            ("POST", "/conversations/upload"),
            ("GET", "/conversations/web"),
            ("GET", "/conversations/{conversation_id}"),
            ("PATCH", "/conversations/{conversation_id}"),
            ("DELETE", "/conversations/{conversation_id}"),
            ("GET", "/conversations/{conversation_id}/download"),
            ("GET", "/conversations/{conversation_id}/messages/{number}"),
            ("PUT", "/conversations/{conversation_id}/messages/{number}/marks"),
            ("PUT", "/conversations/{conversation_id}/project"),
            # Projects (#281): to whoever isn't in one, it doesn't exist.
            ("GET", "/projects"),
            ("POST", "/projects"),
            ("GET", "/projects/without-manager"),
            ("GET", "/projects/{project_id}"),
            ("PUT", "/projects/{project_id}"),
            ("DELETE", "/projects/{project_id}"),
            ("GET", "/projects/{project_id}/members"),
            ("GET", "/projects/{project_id}/people"),
            ("PUT", "/projects/{project_id}/members/{who}"),
            ("DELETE", "/projects/{project_id}/members/{who}"),
            # What is remembered about a person (#282).
            ("GET", "/memories"),
            ("POST", "/memories"),
            ("DELETE", "/memories"),
            ("PUT", "/memories/choice"),
            ("GET", "/memories/download"),
            ("POST", "/memories/upload"),
            ("PUT", "/memories/{memory_id}"),
            ("DELETE", "/memories/{memory_id}"),
            # Assistants that people build (#288).
            ("GET", "/studio/assistants"),
            ("POST", "/studio/assistants"),
            ("POST", "/studio/assistants/from-file"),
            ("POST", "/studio/assistants/from-file/look"),
            ("GET", "/studio/assistants/{assistant_id}/file"),
            ("GET", "/studio/assistants/{assistant_id}"),
            ("PUT", "/studio/assistants/{assistant_id}"),
            ("DELETE", "/studio/assistants/{assistant_id}"),
            ("PUT", "/studio/assistants/{assistant_id}/sharing"),
            ("PUT", "/studio/assistants/{assistant_id}/offer"),
            ("DELETE", "/studio/assistants/{assistant_id}/offer"),
            ("GET", "/studio/assistants/{assistant_id}/versions"),
            ("POST", "/studio/assistants/{assistant_id}/versions/{number}/restore"),
            (
                "POST",
                "/studio/assistants/{assistant_id}/versions/{number}/checks/{check}",
            ),
            # Workflows that people build (#977).
            ("GET", "/studio/workflows/steps"),
            ("POST", "/studio/workflows/check"),
            ("GET", "/studio/workflows"),
            ("POST", "/studio/workflows"),
            ("GET", "/studio/workflows/{assistant_id}"),
            ("PUT", "/studio/workflows/{assistant_id}"),
            ("POST", "/studio/workflows/{assistant_id}/publish"),
            ("POST", "/studio/workflows/{assistant_id}/runs"),
            ("GET", "/studio/workflow-runs"),
            ("GET", "/studio/workflow-runs/{run_id}"),
            ("POST", "/studio/workflow-runs/{run_id}/stop"),
            # How long conversations are kept, and holds (#622).
            ("GET", "/conversation-rules"),
            ("PUT", "/conversation-rules"),
            ("POST", "/conversation-rules/preview"),
            ("POST", "/conversation-rules/holds"),
            ("POST", "/conversation-rules/holds/{hold_id}/end"),
            ("POST", "/conversation-rules/holds/{hold_id}/go-on"),
            # Reading other people's conversations (#622).
            ("GET", "/conversation-access"),
            ("POST", "/conversation-access"),
            ("GET", "/conversation-access/mine"),
            ("DELETE", "/conversation-access/{access_id}"),
            ("GET", "/conversation-access/{access_id}/conversations"),
            (
                "GET",
                "/conversation-access/{access_id}/conversations/{of}/{conversation_id}",
            ),
            ("GET", "/conversation-access/{access_id}/download"),
            ("GET", "/mail"),
            ("PUT", "/mail/server"),
            ("DELETE", "/mail/server"),
            ("PUT", "/mail/sender"),
            ("POST", "/mail/test"),
            ("GET", "/identity/providers"),
            ("PUT", "/identity/providers/{kind}"),
            ("PUT", "/identity/providers/{kind}/state"),
            ("DELETE", "/identity/providers/{kind}"),
            ("PUT", "/identity/providers/{kind}/joining"),
            ("GET", "/identity/join-requests"),
            ("POST", "/identity/join-requests/decide"),
            ("GET", "/notifications/mail"),
            ("PUT", "/notifications/mail"),
            ("GET", "/connected-tools"),
            ("POST", "/connected-tools"),
            ("GET", "/connected-changes"),
            ("POST", "/connected-changes"),
            ("POST", "/connected-changes/{change_id}/approve"),
            ("POST", "/connected-changes/{change_id}/refuse"),
            ("GET", "/my-connections"),
            ("PUT", "/my-connections/{name}"),
            ("DELETE", "/my-connections/{name}"),
            ("GET", "/connections"),
            ("POST", "/connections"),
            ("PUT", "/connections/{name}"),
            ("DELETE", "/connections/{name}"),
            ("PUT", "/connections/{name}/access"),
            ("POST", "/connections/{name}/test"),
            ("GET", "/connections/{name}/views"),
            ("GET", "/review-fields"),
            ("GET", "/review-fields/overview"),
            ("POST", "/review-fields"),
            ("PUT", "/review-fields/{field_id}"),
            ("DELETE", "/review-fields/{field_id}"),
            ("GET", "/review-fields/{field_id}/reviewers"),
            ("PUT", "/review-fields/{field_id}/reviewers/{principal_id}"),
            ("DELETE", "/review-fields/{field_id}/reviewers/{principal_id}"),
            ("POST", "/reviews"),
            ("GET", "/reviews"),
            ("GET", "/reviews/me"),
            ("PUT", "/reviews/me"),
            ("GET", "/reviews/comparisons"),
            ("POST", "/reviews/comparisons/{name}/{item_id}"),
            ("GET", "/reviews/{item_id}"),
            ("POST", "/reviews/{item_id}/claim"),
            ("POST", "/reviews/{item_id}/answer"),
            ("POST", "/reviews/{item_id}/pass"),
            ("POST", "/reviews/{item_id}/withdraw"),
            ("PUT", "/reviews/{item_id}/training"),
            ("PUT", "/reviews/{item_id}/sharing"),
            ("POST", "/knowledge/search"),
            ("PUT", "/ratings/answers/{request_id}"),
            ("PUT", "/ratings/reviews/{item_id}"),
            ("GET", "/ratings/models"),
            ("GET", "/ratings/examples"),
            ("POST", "/ratings/session/ask"),
            ("GET", "/ratings/session"),
            ("PUT", "/ratings/session"),
            ("POST", "/ratings/sessions"),
            ("GET", "/ratings/sessions"),
            ("DELETE", "/reviews/{item_id}"),
            # The updates of this Coordinator (#602).
            ("GET", "/backups"),
            ("POST", "/backups/orders"),
            ("DELETE", "/backups/orders"),
            ("GET", "/model-store"),
            ("POST", "/model-store/orders"),
            ("DELETE", "/model-store/orders"),
            # What works and what doesn't (#891).
            ("GET", "/diagnosis"),
            ("POST", "/diagnosis/checks"),
            ("PUT", "/diagnosis/details"),
            ("GET", "/diagnosis/support-file"),
            ("POST", "/diagnosis/support-file"),
            ("DELETE", "/diagnosis/support-file"),
            # Training a model (#945)
            ("GET", "/training"),
            ("POST", "/training/orders"),
            ("DELETE", "/training/orders"),
            ("POST", "/training/examples"),
            ("GET", "/training/experts"),
            ("POST", "/training/experts"),
            ("GET", "/training/records/{name}"),
            ("DELETE", "/training/examples/{key}"),
            ("GET", "/service-desk"),
            ("POST", "/service-desk/orders"),
            ("DELETE", "/service-desk/orders"),
            ("GET", "/updates"),
            ("PUT", "/updates/settings"),
            ("PUT", "/updates/approval"),
            ("DELETE", "/updates/approval"),
            ("POST", "/updates/requests"),
            # How much the models are used (#272).
            ("GET", "/usage"),
            ("GET", "/usage/requests"),
            ("GET", "/first-page"),
            # Whether the models treat people alike (#276).
            ("GET", "/governance/fairness"),
            ("GET", "/governance/fairness/results"),
            ("POST", "/governance/fairness/results"),
            ("GET", "/governance/fairness/results/{result_id}"),
            ("PUT", "/governance/fairness/results/{result_id}/decision"),
            ("GET", "/governance/fairness/sets/{set_id}"),
            ("POST", "/governance/fairness/sets"),
            ("PUT", "/governance/fairness/sets/{set_id}"),
            ("DELETE", "/governance/fairness/sets/{set_id}"),
            ("PUT", "/first-page"),
            ("GET", "/settings"),
            ("PUT", "/settings/{key}"),
            # What the API can do (#637).
            ("GET", "/openapi.json"),
            ("GET", "/jobs"),
            ("GET", "/jobs/{name}/runs"),
            ("PUT", "/jobs/{name}"),
            ("POST", "/jobs/{name}/run"),
            ("GET", "/identity/service-accounts"),
            ("POST", "/identity/service-accounts"),
            ("POST", "/identity/service-accounts/{principal_id}/disable"),
            ("GET", "/operational-mode"),
            ("PUT", "/operational-mode"),
            ("GET", "/node-policy"),
            ("PUT", "/node-policy"),
            ("GET", "/inference-providers"),
            ("POST", "/inference-providers"),
            ("POST", "/inference-providers/{name}/test"),
            ("POST", "/inference-providers/{name}/enable"),
            ("POST", "/inference-providers/{name}/disable"),
            ("DELETE", "/inference-providers/{name}"),
            ("GET", "/nodes/enrolment-tokens"),
            ("POST", "/nodes/enrolment-tokens"),
            ("POST", "/nodes/enrolment-tokens/{token_id}/revoke"),
            ("POST", "/nodes/{node_key}/revoke"),
            ("PUT", "/nodes/{node_key}/answers"),
            ("GET", "/rpc-clusters"),
            ("POST", "/rpc-clusters"),
            ("GET", "/rpc-clusters/{cluster_id}"),
            ("PATCH", "/rpc-clusters/{cluster_id}"),
            ("PUT", "/rpc-clusters/{cluster_id}/members"),
            ("POST", "/rpc-clusters/{cluster_id}/start"),
            ("POST", "/rpc-clusters/{cluster_id}/stop"),
            ("GET", "/rpc-models"),
            ("DELETE", "/rpc-clusters/{cluster_id}"),
            ("GET", "/application-keys"),
            ("POST", "/application-keys"),
            ("POST", "/application-keys/{key_id}/revoke"),
            ("GET", "/api/wireguard/status"),
            ("GET", "/api/wireguard/users"),
            ("POST", "/api/wireguard/users"),
            ("DELETE", "/api/wireguard/users/{peer_id}"),
            ("GET", "/api/wireguard/peers.conf"),
            ("GET", "/api/wireguard/screen"),
            ("GET", "/api/wireguard/owners"),
            ("GET", "/egress"),
            ("GET", "/egress/export"),
            ("GET", "/notifications"),
            ("GET", "/notifications/unread"),
            ("POST", "/notifications/read-all"),
            ("POST", "/notifications/{notification_id}/read"),
            ("GET", "/router-policy"),
            ("PUT", "/router-policy"),
            ("GET", "/inference/engines"),
            ("POST", "/inference/route-preview"),
            ("GET", "/model-rules"),
            ("GET", "/model-rules/changes"),
            ("PUT", "/model-rules/{scope}"),
            ("DELETE", "/model-rules/{scope}"),
        ]
    )


def test_enrolment_tokens_need_an_admin_or_operator(coordinator):
    # #337: an operator lists and revokes enrolment tokens; a member or an
    # auditor can't, and revoking is recorded with who did it.
    client, infra = coordinator
    invite(infra, "olga", "operator")
    invite(infra, "mia", "member")
    invite(infra, "aud", "auditor")
    op = bearer(token("olga"))
    made = client.post("/nodes/enrolment-tokens", headers=op, json={})
    assert made.status_code == 201, made.text
    token_id = made.json()["id"]
    r = client.get("/nodes/enrolment-tokens", headers=op)
    listed = [(t["id"], t["created_by_name"]) for t in r.json()["tokens"]]
    assert r.status_code == 200 and listed == [(token_id, "olga")]
    assert made.json()["token"] not in r.text
    for who in ("mia", "aud"):
        other = bearer(token(who))
        assert client.get("/nodes/enrolment-tokens", headers=other).status_code == 403
        assert (
            client.post(
                f"/nodes/enrolment-tokens/{token_id}/revoke", headers=other
            ).status_code
            == 403
        )
    r = client.post(f"/nodes/enrolment-tokens/{token_id}/revoke", headers=op)
    assert r.status_code == 200, r.text
    (olga,) = rows(
        infra,
        "SELECT p.principal_id FROM nettrades_principal p WHERE p.display_name = 'olga'",
    )[0]
    assert rows(
        infra,
        "SELECT revoked_by FROM nettrades_node_enrolment_token WHERE id = %s",
        token_id,
    ) == [(olga,)]


def test_me_and_invitations_api(coordinator):
    client, infra = coordinator
    invite(infra, "adam", "admin")
    invite(infra, "olga", "operator")
    admin, op = bearer(token("adam")), bearer(token("olga"))
    me = client.get("/identity/me", headers=admin).json()
    assert me["roles"] == ["admin"] and me["principal_id"].startswith("prn_")
    assert client.get("/identity/me", headers={"X-API-Key": KEY}).status_code == 403

    assert (
        client.post(
            "/identity/invitations",
            headers=op,
            json={"email": "x@example.org", "role": "member"},
        ).status_code
        == 403
    )
    r = client.post(
        "/identity/invitations",
        headers=admin,
        json={"email": "Xu@Example.org", "role": "member"},
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["email"] == "xu@example.org" and inv["invited_by"] == me["principal_id"]
    r = client.post(
        "/identity/invitations",
        headers=admin,
        json={"email": "x@example.org", "role": "root"},
    )
    assert r.status_code == 422
    listed = client.get("/identity/invitations", headers=admin).json()
    assert [i["invitation_id"] for i in listed["invitations"]] == [inv["invitation_id"]]
    assert (
        client.delete(
            f"/identity/invitations/{inv['invitation_id']}", headers=admin
        ).status_code
        == 204
    )
    assert (
        client.delete(
            f"/identity/invitations/{inv['invitation_id']}", headers=admin
        ).status_code
        == 404
    )
    assert client.get("/identity/invitations", headers=admin).json() == {
        "invitations": [],
        "next": None,
        "can_mail": False,
    }
