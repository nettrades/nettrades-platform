# Identity and sign-in (Coordinator)

People sign in to the Coordinator through **its own Keycloak**. The Coordinator API checks each access token **offline** and maps it to a NETTRADES **principal**. What a principal may do is decided by NETTRADES' own tables (roles and memberships, #29), never by Keycloak roles. Decisions: ADR-034 (identity), ADR-028 (tenant), ADR-044 (workspaces). Issue: #261 (phase 1).

## How it fits together

```text
browser / Launcher ──(authorisation code + PKCE)──▶ Keycloak (NETTRADES_ID_HOST, realm nettrades)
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

## The first administrator

Nobody can invite the first person, so the installation makes an account for them. Show its address, e-mail and first password with:

```bash
./scripts/nettrades first-sign-in
```

- The e-mail address is `ADMIN_EMAIL` from `deploy/docker/.env`. Without a real one (an installation without a public domain name asks nobody for it), it is `admin@nettrades.internal`.
- The first password is only in OpenBao. It opens nothing but the page where the person chooses their own.
- The person becomes the `owner`. Once there is an owner, `init-keycloak.sh` makes nobody else.
- The invitation lasts 90 days. After that, run `scripts/init-keycloak.sh` again.

## The address of the sign-in pages

`NETTRADES_ID_HOST` in `deploy/docker/.env`. The installation sets it when it sets `DOMAIN`:

| `DOMAIN` | People sign in at |
|---|---|
| a public domain name, such as `ai.example.org` | `id.ai.example.org`. This name needs a DNS entry too |
| an IP address, `localhost`, or a name such as `nas.local` | the same address: those have no names below them |

You can choose another name below `DOMAIN`, such as `login.ai.example.org`; it stays when an installation runs again. Then run `scripts/init-keycloak.sh`.

## The web interface

The chat (`/chat`) and the administration (`/admin`) are one app, `nettrades-ui`. It is an OpenID Connect client of its own (`app/signin.py`, `app/sessions.py`).

- **Sign-in.** Authorisation code with PKCE, `state` and `nonce`. A signed cookie remembers for ten minutes which sign-in the browser began; a code that comes back to another browser is refused.
- **The browser holds only a random number**, in a cookie that scripts can't read, that is sent over https only, and that no other site's page can make it send. The tokens stay on the server.
- **Sessions are in Valkey**, encrypted with a key made from that number. Valkey stores only its hash, so its content opens nothing. Any replica can answer, and signing out counts on all of them.
- **Renewal.** 45 seconds before the access token ends, the app gets a new one and asks `GET /identity/me` again. A role that was taken away, or an account that was closed, therefore counts within five minutes. However many requests come at once, one renews.
- **A session ends** after 30 minutes without use (Keycloak's setting) and after 12 hours in any case.
- **The administration works as the person**: its requests carry the person's own access token, so the Coordinator applies their role and records their name. Operators and auditors see the pages their role can use. Backups, containers and voice settings, which the app does itself, are for administrators.
- **The chat asks as the person** too, with their access token, so the rule for the models of their workspace applies and the record of a request names both. Somebody in more than one workspace has a menu for it. Without a sign-in, which only works on the computer itself or with `ALLOW_ANONYMOUS_UI=true`, the app asks with its service key.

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
| `GET/POST/DELETE /identity/invitations`, `GET /identity/people` | yes | admin |
| `/review-fields` | yes | any for the list; admin for the rest |
| `/reviews` | no (403) | any, for [their own questions and those they are asked](expert-review.md) |
| `GET /identity/service-accounts` | yes | admin or auditor |
| `POST /identity/service-accounts`, `POST /identity/service-accounts/{id}/disable` | yes | admin |
| `GET /identity/me` | no (403) | any |
| `GET /v1/models`, `POST /v1/chat/completions`, `POST /runs` | yes, and application keys | any, in a workspace they are a member of |
| `POST /application-keys`, `GET /application-keys`, `POST /application-keys/{id}/revoke` | yes | any, for their own keys; admin for every key and for service accounts' keys; auditor lists every key |

`owner` holds every role. The service key keeps working for service-to-service calls until ADR-044's service identities replace it. A token sent to any other route is refused (401): the middleware lets a JWT through only to routes that declare `require_principal`, or `require_access` with `people=True`.

Change records name the principal ID (`changed_by`), or `service` for the service key. A program that uses the service key, such as the Launcher, says for whom it works: the header `X-NETTRADES-On-Behalf-Of` holds the person's name (UTF-8, percent-encoded, at most 120 characters), and the record says `service:<name>`. Only the service key may send it; with an access token the answer is 403, because the token already says who it is.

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
5. It stores the `nettrades-ui` client secret in OpenBao, and in `deploy/docker/secrets/ui/` (0600), which only the web interface mounts.
6. While the platform has no owner, it makes the [first administrator](#the-first-administrator) (`identity/first_administrator.py`).

Administrator secrets are under `secret/nettrades-admin/keycloak`, which no service token can read:

```bash
scripts/init-openbao.sh admin-get KEYCLOAK_BREAK_GLASS_PASSWORD   # prints it; use with care
scripts/init-keycloak.sh --check                                  # can break-glass sign in?
```

The **admin console** is not routed by Traefik. It listens on `127.0.0.1:${KEYCLOAK_ADMIN_PORT:-8081}` only; from another computer, use an SSH tunnel. Users sign in at `https://NETTRADES_ID_HOST`, where only `/realms/` and `/resources/` are routed.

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
| `NETTRADES_ID_HOST` | The host of the sign-in pages (see above) |
| `NETTRADES_WEB_URL` | Web interface: its own address, `https://<domain>`. Another address leads there to sign in |
| `NETTRADES_OIDC_INTERNAL_URL` | Web interface: the realm on the internal network |
| `NETTRADES_UI_CLIENT_SECRET_FILE` | Web interface: the file with its client secret |
| `NETTRADES_SESSIONS_URL` | Web interface: the Valkey for the sessions. Unset: in memory, for development |
| `KEYCLOAK_ADMIN_PORT` | Host port of the admin console on 127.0.0.1 (default 8081) |
