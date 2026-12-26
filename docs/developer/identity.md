# Identity and sign-in (Coordinator)

People sign in to the Coordinator through **its own Keycloak**. The Coordinator API checks each access token **offline** and maps it to a NETTRADES **principal**. What a principal may do is decided by NETTRADES' own tables (roles and memberships, #29), never by Keycloak roles. Decisions: ADR-034 (identity), ADR-028 (tenant), ADR-044 (workspaces). Issue: #261 (phase 1).

## How it fits together

```text
browser / Launcher ──(authorisation code + PKCE)──▶ Keycloak (id.<domain>, realm nettrades)
        │ access token (5 min, aud=nettrades-api)
        ▼
langgraph-server ── identity/tokens.py: signature (RS256/ES256), iss, aud, exp/nbf, typ=Bearer
        │          keys cached; refetched on an unknown kid at most once a minute
        ├── identity/principals.py: (iss, sub) → principal; first sign-in uses an invitation
        └── identity/access.py: require_principal(roles) on each route
```

- **No call to Keycloak per request.** Only the realm's public keys are fetched, and they are cached. A Keycloak restart delays sign-ins, but signed-in people and services carry on.
- **Fail closed.** If the keys can't be fetched, the token is refused.
- **Only standard claims** are read: `sub`, `email`, `email_verified` and `name`.
- **Keycloak's IDs stay in one table**, `nettrades_principal_identity`. Every other table uses the principal ID (`prn_…`).

## Signing in for the first time: invitations

There is no self-registration. An administrator invites an e-mail address with a tenant role:

```bash
curl -X POST https://<domain>/api/identity/invitations \
  -H "Authorization: Bearer <admin token>" \
  -d '{"email": "ada@example.org", "role": "operator", "days": 7}'
```

The invited person signs in through Keycloak. On their first request, a matching **verified** e-mail address uses the invitation. A single transaction then:
- creates the principal;
- links the identity;
- grants the role;
- adds the principal to the default workspace as a member;
- records each change.

An invitation can be used once. A new invitation for the same address replaces the open one. `DELETE /identity/invitations/{id}` revokes an invitation. Only an owner may invite another owner.

## Roles on the administration routes

| Route | Service key | Signed in: role needed |
|---|---|---|
| `GET /operational-mode`, `GET /node-policy`, `GET /inference-providers`, `GET /router-policy`, `GET /model-rules`, `GET /model-rules/changes`, `GET /recovery-kit`, `GET /jobs`, `GET /jobs/{name}/runs`, `GET /settings`, `GET /inference/engines`, `POST /inference/route-preview` | yes | admin, operator or auditor |
| `GET /audit` | yes | admin or auditor |
| `/files` | yes, with the header `X-NETTRADES-Workspace` | any, as a member of the workspace; no role opens another workspace's files |
| `PUT /operational-mode`, `PUT /settings/{key}`, `PUT /jobs/{name}`, `PUT /node-policy`, `PUT /router-policy`, `PUT`/`DELETE /model-rules/{scope}`, provider register/enable/disable/delete | yes | admin |
| `POST /inference-providers/{name}/test`, `GET`/`POST /nodes/enrolment-tokens`, `POST /nodes/enrolment-tokens/{id}/revoke`, `POST /nodes/{node_key}/revoke`, `POST /jobs/{name}/run` | yes | admin or operator |
| `GET /rpc-clusters`, `GET /rpc-clusters/{id}` | yes | admin, operator or auditor |
| `POST`/`PATCH`/`DELETE /rpc-clusters`, `PUT /rpc-clusters/{id}/members` | yes | admin |
| `GET/POST/DELETE /identity/invitations` | yes | admin |
| `GET /identity/service-accounts` | yes | admin or auditor |
| `POST /identity/service-accounts`, `POST /identity/service-accounts/{id}/disable` | yes | admin |
| `GET /identity/me` | no (403) | any |
| `POST /application-keys`, `GET /application-keys`, `POST /application-keys/{id}/revoke` | yes | any, for their own keys; admin for every key and for service accounts' keys; auditor lists every key |

`owner` holds every role. The service key keeps working for service-to-service calls until ADR-044's service identities replace it. A token sent to any other route is refused (401): the middleware lets a JWT through only to routes that declare `require_principal`.

Change records name the principal ID (`changed_by`), or `service` for the service key. A screen that uses the service key, such as the admin console, says for whom it works: the header `X-NETTRADES-On-Behalf-Of` holds the person's name (UTF-8, percent-encoded, at most 120 characters), and the record says `service:<name>`. Only the service key may send it; with an access token the answer is 403, because the token already says who it is.

Every administration route answers **403** to an application key (`ntk_c_...`), whether the key is valid or not. Application keys work only on the public routes (see [Application keys](application-keys.md)).

## Service accounts

A script, a service or another application is a **service account**, not a person. It can't sign in, and it holds no role. It uses the public API with an [application key](application-keys.md), in the workspaces it is a member of.

```bash
# Make one. Without "workspace_ids" it is a member of the default workspace.
curl -X POST https://<domain>/api/identity/service-accounts \
  -H "Authorization: Bearer <admin token>" -H "Content-Type: application/json" \
  -d '{"name": "Nightly report"}'

# Make its key, with the principal_id of the answer. The key is shown once.
curl -X POST https://<domain>/api/application-keys \
  -H "Authorization: Bearer <admin token>" -H "Content-Type: application/json" \
  -d '{"name": "report server", "scopes": ["inference"], "principal_id": "prn_..."}'

# Stop it: its keys are revoked in the same step.
curl -X POST https://<domain>/api/identity/service-accounts/prn_.../disable \
  -H "Authorization: Bearer <admin token>" -H "Content-Type: application/json" \
  -d '{"reason": "replaced"}'
```

An account that is disabled stays in the list, with who disabled it, when and why. It can't be enabled again: make a new one.

## Audit

- **`nettrades_signin_event`** records:
  - `signed_in`, once per Keycloak session;
  - `first_signin`, when an invitation is used;
  - `refused`, with a short reason such as `not_invited`, `principal_disabled` or `invalid_token`.
- Refusals are limited to 60 rows a minute per process; any beyond that are counted in the service log.
- No event row holds a token or a Keycloak ID.
- Tenancy changes, including invitations, are in `nettrades_tenancy_change`.
- Keycloak keeps its own sign-in and admin events (30 days). Admin event details are off, because they would copy request bodies.

## Installing: `scripts/init-keycloak.sh`

Run it after `init-openbao.sh`. It is idempotent; a second run reports `no changes`.

1. It creates a temporary bootstrap administrator and stores it in OpenBao, so a run that stops half-way can resume. The administrator is made with Keycloak's own `bootstrap-admin` command; Keycloak stops for a few seconds meanwhile.
2. It configures Keycloak through `identity/keycloak_admin.py`, the only code that calls Keycloak's Admin API:
   - realm `nettrades`: no self-registration, brute-force protection, a password policy, TOTP available, access tokens of 5 minutes, refresh tokens that rotate;
   - clients `nettrades-api` (the audience), `nettrades-ui` (confidential, PKCE) and `nettrades-launcher` (public, PKCE, loopback redirects);
   - anonymous client registration refused.
3. It creates the **break-glass administrator** `nettrades-break-glass`. Its password is stored in OpenBao *before* the account exists, so it can't be lost.
4. It deletes the temporary administrator.
5. It stores the `nettrades-ui` client secret in OpenBao.

Administrator secrets are under `secret/nettrades-admin/keycloak`, which no service token can read:

```bash
scripts/init-openbao.sh admin-get KEYCLOAK_BREAK_GLASS_PASSWORD   # prints it; use with care
scripts/init-keycloak.sh --check                                  # can break-glass sign in?
```

The **admin console** is not routed by Traefik. It listens on `127.0.0.1:${KEYCLOAK_ADMIN_PORT:-8081}` only; from another computer, use an SSH tunnel. Users sign in at `https://id.<domain>`, where only `/realms/` and `/resources/` are routed.

## Database

Keycloak has its own database, `keycloak`, and its own role, `nettrades_keycloak`, with no superuser rights. Both are created by infra-migrate (`db_roles.ensure_keycloak_database`). The role's password is in `deploy/docker/secrets/keycloak-db/` (0600), and only the keycloak service mounts it. Keycloak and the Coordinator can't connect to each other's databases.

## Break-glass recovery

If the break-glass password in OpenBao no longer works (someone changed it in the console), `init-keycloak.sh` stops with an error rather than guessing. To recover:

1. Make a new temporary administrator. With the server stopped:

   ```bash
   cd deploy/docker && docker compose stop keycloak
   KC_TMP_USER=tmp-recovery KC_TMP_PASSWORD="$(head -c 30 /dev/urandom | base64)" \
     docker compose run --rm --no-deps -T -e KC_TMP_USER -e KC_TMP_PASSWORD keycloak \
     bootstrap-admin user --username:env KC_TMP_USER --password:env KC_TMP_PASSWORD --no-prompt
   docker compose up -d keycloak
   ```

2. Sign in to the admin console as that user. Set a new password for `nettrades-break-glass`, store it with `printf %s "$NEW" | scripts/init-openbao.sh admin-put KEYCLOAK_BREAK_GLASS_PASSWORD`, then delete `tmp-recovery`.

If Keycloak itself is unavailable, the service key still administers the Coordinator. PostgreSQL's bootstrap account works through `docker exec` inside the postgres container.

## Scaling

- **Keycloak.** Phase 1 runs one Keycloak per Coordinator, with a local cache (`KC_CACHE=local`). For several Keycloak nodes, switch to the distributed cache and put the nodes behind Traefik. The database and realm stay as they are.
- **langgraph-server.** Each replica checks tokens on its own, with no shared state. The key cache and the sign-in de-duplication are per process, so with N replicas a session is recorded at most N times.
- **Load.** Per request, the token check is one signature verification and one indexed principal lookup.

## Settings

| Variable | Meaning |
|---|---|
| `NETTRADES_OIDC_ISSUER` | The realm URL tokens are issued by, e.g. `https://id.<domain>/realms/nettrades` (https; http only for localhost). Unset: service key only |
| `NETTRADES_OIDC_AUDIENCE` | The audience accepted: `nettrades-api` |
| `NETTRADES_OIDC_JWKS_URL` | Where to fetch the keys if not the issuer's public URL (compose: `http://keycloak:8080/...`) |
| `KEYCLOAK_ADMIN_PORT` | Host port of the admin console on 127.0.0.1 (default 8081) |
