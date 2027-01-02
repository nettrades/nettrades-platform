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

## The Launcher

A person signs in under **Settings, Your organisation** with the address that they open in a browser (#377). The code is `launcher/sign-in.js` (the protocol) and `launcher/main/sign-in.js` (the browser, the store, the page's requests).

1. The Launcher reads `<address>/api/.well-known/oauth-protected-resource` ([RFC 9728](https://www.rfc-editor.org/rfc/rfc9728)), which names the Coordinator and its Keycloak. An answer for another address is refused.
2. The person's own browser opens Keycloak. The answer comes back to a port of `127.0.0.1` that is open for this sign-in only, for five minutes at most ([RFC 8252](https://www.rfc-editor.org/rfc/rfc8252)). PKCE (S256), `state` and the issuer ([RFC 9207](https://www.rfc-editor.org/rfc/rfc9207)) are checked.
3. The access token lasts five minutes and stays in the memory of the main process. The refresh token works once, and each new one is stored encrypted with the computer's keychain. Without a keychain nothing is stored, and the person signs in again after each start.
4. `GET /identity/me` says who it is. The page gets the name, the address and the roles, never a token.

The Coordinator's screens then act as that person: a request carries their token, and the change record holds their principal ID. A person stays signed in for 14 days without use and for 90 days at most (`offlineSessionIdleTimeout` and `offlineSessionMaxLifespan` of the realm). **Sign out** ends the session in Keycloak too. Removing somebody's access takes effect at once, because the Coordinator looks at its own tables with every request.

On the Coordinator's own computer, where the Launcher finds the service key, it works without a sign-in as before.

## People, invitations and roles

For the administrator there is a [guide](../user/people-and-roles.md). The panel is `launcher/people-admin.js`, in the admin console and in the Launcher. The routes are in `src/core/routes/people.py`, the rules in `identity/people.py` and the accounts in `identity/accounts.py`.

There is no self-registration. An administrator invites an e-mail address with a role:

```bash
curl -X POST https://<domain>/api/identity/invitations \
  -H "Authorization: Bearer <admin token>" -H "Content-Type: application/json" \
  -d '{"email": "ada@example.org", "role": "operator", "days": 7}'
```

The Coordinator makes the account in Keycloak and answers with a `first_password`, once. `account` in the answer says what became of it:

| `account` | Meaning |
|---|---|
| `ready` | There is a first password. Keycloak asks for an own one at the first sign-in |
| `elsewhere` | The person signs in with a connected provider or directory, or the request had `"account": false`. No password, but an `invitation_link` |
| `unavailable` | Keycloak didn't answer. The invitation counts; `POST /identity/invitations/{id}/password` makes the password later |
| `not_set_up` | There is no `nettrades-people` client secret yet: run `scripts/init-keycloak.sh` |

**By e-mail (#624).** With `"mail": true`, and with `POST /identity/invitations/{id}/mail` for one that is open, Keycloak mails the person a link where they choose their password.

- `mailed` in the answer says whether the mail server took the mail. Then `first_password` is null: nobody has one to pass on. When it is false, also because nobody knows, the answer has the first password, so the administrator can go on.
- `can_mail` in `GET /identity/invitations` says whether Keycloak has a mail server ([Forgot password](#forgot-password)).
- The link is Keycloak's own (`execute-actions-email`). It works once and until the invitation ends, for three days at most. It leads to a page with a button, so a program that opens the links of a mail uses nothing up.
- The mail is sent during the request and not by a background job: the administrator hears at once whether it went. The words are in `deploy/docker/keycloak/themes/nettrades/email`.
- It is for an account with a password in Keycloak. Somebody with the organisation's own sign-in gets a link from the administrator, as below.

The invited person signs in through Keycloak. On their first request, a matching **verified** e-mail address uses the invitation, unless it has a link. A single transaction then:
- creates the principal;
- links the identity;
- grants the role;
- adds the principal to the default workspace as a member;
- records each change.

**An invitation with a link** (`elsewhere`) is for somebody whose account is at the organisation's own provider. The address that a provider sends may be missing, unverified or another one, so it decides nothing here:

1. The answer holds `invitation_link`, once: `https://<domain>/auth/invited#nti_…`. The database keeps the SHA-256 of the secret. The secret is behind the `#`, so no server on the way logs it.
2. The page uses nothing up until the person presses the button, because mail and chat programs open links to look at them. The secret then waits in the signed cookie of the sign-in, for ten minutes.
3. After Keycloak has said who it is, the web interface calls `POST /identity/invitations/accept` with the person's token and `{"link": "nti_…"}`. `joined` is false when they belong to the organisation already, and the link stays unused.
4. The first sign-in is on the web. After that the person can use the Launcher too.

`POST /identity/invitations/{id}/link` makes a new link and ends the one before. Such an invitation can't be used by its address, and has no password (409). A link needs `NETTRADES_WEB_URL` (409 without it).

An invitation can be used once. A new invitation for the same address replaces the open one. An address whose account belongs to somebody of the organisation is refused (409), and their password stays.

**Rules for every change**, whoever asks:
- Only an owner makes, changes, closes or gives a password to an owner (403 otherwise).
- There is always an owner who can sign in (409). Changes to people wait for each other (an advisory lock), so two at once can't remove the last two.
- Nobody closes their own account.

**Closing an account** counts for the next request, because the Coordinator looks the person up each time. Their application keys are revoked in the same transaction. Keycloak is told at once: the account is disabled and its sessions end. A job queued in that transaction (`identity.end_signin`) does it again, up to 24 times over most of a day, for when Keycloak was away. Opening an account again needs Keycloak (503 without it), and brings no old session back.

**The list** is made for very many people: pages by name (`after`), a search by the start of any word, by role, and closed accounts apart. A search looks at 2,000 people at most and then says `many`. With a million people, a page takes about 3 ms and the broadest search about 75 ms.

**Workspaces** (`src/core/workspaces.py`, `src/core/routes/workspaces.py`, panel `launcher/workspaces-admin.js`): an administrator of the organisation makes, renames, archives and restores them, and an auditor reads them. The administrator of a workspace (role `admin` in `nettrades_workspace_membership`) manages its members only, on the web page `/workspaces`; every other workspace is a 404 for them. To add somebody they search `GET /workspaces/{id}/candidates` with at least two letters, which gives 8 people at most, with name and address. An archived workspace keeps its content and its members, but the membership and the application keys don't count until it is back.

**Groups** (`src/core/groups.py`, `src/core/routes/groups.py`, [#842](https://github.com/nettrades/nettrades-platform/issues/842)): a group opens workspaces for the people in it, as members and never as administrators, and gives no role. Whatever asks "may they use this workspace?" reads the view `nettrades_workspace_access`, which adds up the direct memberships and those of the groups; `nettrades_workspace_membership` holds only who was put in directly. Leaving a group, taking a workspace off it and deleting it revoke in the same transaction the application keys of everybody who has no other way in. Every change is in `nettrades_tenancy_change`, and after a restore what was closed since the backup is closed again. With 100,000 people in 1,000 groups and 200 workspaces, the check of a request takes less than half a millisecond in the database.

**What the Coordinator may do in Keycloak.** It signs in as the client `nettrades-people`, whose one right is `manage-users` of the realm `nettrades`. It can't read or change clients, the realm's settings or identity providers, and can't give anybody rights in Keycloak. `init-keycloak.sh` takes any other right away from it again. `test_keycloak_integration.py` checks this with a real Keycloak.

**A new password on the server** (`src/core/new_password.py`): `nettrades new-password [address] [--second-factor] [--yes]` is for the only owner, who can't ask anybody. It runs in the Coordinator's container and uses the same code as **New password** under People. Without an address it takes the only owner; when there are several, it lists them. It is in the record of changes as done by `server`, and the owners and administrators hear of it under the bell. Whoever can use Docker on the server can run it; there is no way to it over the network. The Launcher on the same computer offers it in the Library: it starts this command, and shows the password once without keeping it. Without a mail server the sign-in page names the command (`footer.ftl` in the theme `deploy/docker/keycloak/themes/nettrades/login`).

## Forgot password

Keycloak sends its own mails through the [mail server of the notifications](notifications.md#by-e-mail) (#624). For people: [the guide](../user/notifications-by-email.md#forgot-password-on-the-sign-in-page).

**How Keycloak gets the settings.** Changing the realm needs Keycloak's administrator, and the password of the mail server is in OpenBao. The Coordinator can read neither. So `scripts/keycloak-mail-console.py` runs on the server once a minute (`nettrades-keycloak-mail-console.timer`, or cron):

1. It asks the Coordinator (`src/core/keycloak_mail.py`) whether Keycloak needs other settings. Mostly the answer is no, and it ends.
2. It reads the password of the mail server and the one of `nettrades-break-glass` from OpenBao. When the server or the user in OpenBao isn't the one that the Coordinator named, somebody is changing it, and it waits.
3. It starts `identity/keycloak_admin.py mail`, which gets the settings through standard input.
4. It tells the Coordinator how it went. `GET /mail` has it as `sign_in`.

After a failure it tries again in ten minutes. Once a day it hands the settings over in any case, so that a restored Keycloak gets them too. Without a mail server, when it is switched off, when the operational mode doesn't allow its place, or with `people.forgot_password` off, Keycloak gets none, and the sign-in page has no **Forgot password?**.

**What the link opens** is a flow of our own in the realm, `nettrades reset password`. `init-keycloak.sh` puts it right when somebody has changed it. Its steps:

1. The e-mail address, and the mail. The page says the same whether there is an account or not.
2. The code of the second factor, for whoever has one. Here and at every sign-in the code before and the one after count too, 30 seconds each, because it changes while somebody types and clocks differ a little.
3. Whoever has no password here is told to use the account of their organisation. An account has one when its attribute `nettrades_password` is `yes`. The Coordinator sets it where it gives a password, and only administrators can see or change it.
4. The new password. Every other session of the person ends, also the long one of a Launcher. This is so wherever somebody chooses a password or sets up a second factor: Keycloak's page has a box for it that isn't ticked, and ours always asks for it (`deploy/docker/keycloak/themes/nettrades`, the one page that we change).

Keycloak sends the same person another mail only after a pause. What it sends isn't in the [record of what leaves](one-way-out.md), which is the Coordinator's own.

**A mail server with a certificate of the organisation's own authority** ([#901](https://github.com/nettrades/nettrades-platform/issues/901)). Keycloak reads the folder `deploy/docker/keycloak/truststores` only when it starts, so the program puts the certificate of the authority there, starts Keycloak again and waits until it is ready. Nobody can sign in for about a minute; whoever is signed in stays so.

- It does this only when the certificate has changed, and when it goes: another password, or the settings once a day, start nothing.
- When Keycloak doesn't start with the certificate, the program takes it away and starts Keycloak without it. Keycloak then gets no mail server, and the page of the administrator says so. The program tries again the next day, or when somebody enters the mail server again.
- Keycloak then trusts this authority for everything that it connects to, also for the organisation's own sign-in provider. It is the administrator's choice whom to trust, so enter only an authority of your own.

**Tests** with a real Keycloak: `test_keycloak_forgot_password.py` and `test_keycloak_own_authority.py`.

## The organisation's own sign-in

An administrator connects Microsoft Entra ID, Google Workspace or another provider with OpenID Connect under **People** (`src/core/identity/providers.py`, `src/core/routes/providers.py`, panel `launcher/providers-admin.js`; for people: [Your organisation's own sign-in](../user/own-sign-in.md)). Keycloak keeps the configuration and asks the provider; the Coordinator has no copy of it.

- **One of each kind,** with a fixed name in Keycloak (`own-entra`, `own-google`, `own-oidc`). So the redirect URI, `<issuer>/broker/<name>/endpoint`, is known before anything is entered.
- **Three states.** `off`: nobody can sign in with it. `test`: only with `/auth/login?with=<kind>`, which passes `kc_idp_hint` on. `on`: it is on the sign-in page. A new one begins in `test`.
- **On needs two things** (409 otherwise): somebody has signed in with it, and an owner can sign in with a password that they have here (ADR-034 f).
- **Fixed to one organisation:** the tenant's own issuer for Entra, the domain (`hd`) for Google, the exact issuer for another one. Keycloak reads the provider's description, and the issuer in it has to be the one entered. Only https addresses with a full name are taken.
- **People are known by the provider's permanent ID.** `trustEmail` is off, so an address from a provider opens no invitation and no existing account. Somebody new comes in with the [personal link](#people-invitations-and-roles) of an invitation. Somebody with an account here joins the two at their first sign-in through the provider, with the password that they have here (Keycloak's own first broker login), and stays the same principal.
- **At Microsoft the permanent ID is the object ID** (`oid`). Its `sub` is [another one for each application](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference), so registering the application anew would make everybody somebody else, and it isn't the ID that synchronisation knows. A mapper in Keycloak takes `oid` as the ID of the link. A sign-in that sends none can't be turned on.
- **The organisation stays** once somebody has signed in, because the same ID could be another person elsewhere. For another provider with OpenID Connect the client ID stays too; at Microsoft and Google the application can be registered anew. Removing a provider also removes who was who there; `POST /identity/people/{id}/password` then gives a person a password.
- **The client's secret** goes to Keycloak and is in no answer. A change without it keeps the one that is there.
- **The record of changes** has every change as the setting `sign_in.<kind>`. It is written before Keycloak is asked. When Keycloak doesn't confirm, a second entry says `not_confirmed`, and the answer is 503.

The Coordinator does this as a second client, `nettrades-providers`, whose one right is `manage-identity-providers`. It can't read people, clients or the realm's settings.

The requests to the provider come from Keycloak and from people's browsers, in every operational mode: they hold who signs in, and nothing of what is done here.

Not there yet: SAML, more than one provider of a kind, groups of the provider, and access that ends the moment the provider says so (SCIM) (ADR-034 e, g).

### Joining without an invitation

An administrator can let people join whom one provider lets in (`src/core/identity/joining.py`, ADR-034 d). For each provider they choose with `PUT /identity/providers/{kind}/joining`:

| `who` | Somebody without an invitation who comes through it |
|---|---|
| `nobody` (at first) | Is refused: `not invited` |
| `approved` | Asks to join. The page says that the request waits, and the administrators get one notification (`join_asked`) when the first request arrives, not one for each person |
| `everyone` | Has joined |

- **It counts only while the provider is on,** and only for a sign-in through it: the access token names the provider.
- **Whoever joins is a member** in the default workspace, and nothing more. An administrator gives other roles afterwards.
- **People are known by the permanent ID.** The name and the address from the provider are shown to the administrator, and open nothing.
- **Not where anybody can have an account:** personal Microsoft accounts and well-known public services are refused. Another provider's issuer is the administrator's own word, so the page asks again before `everyone`.
- `GET /identity/join-requests` lists who waits, the longest first. `POST /identity/join-requests/decide` takes up to 100 at once, all or none. `create_principal` and `refuse_join` in the change record say who decided.
- **Requests go after 30 days,** decided or not. Whoever was refused can ask again then. Removing the provider, or connecting another organisation, forgets the requests and the choice.
- A closed account stays closed: it doesn't join again. Somebody whose data were deleted is new, so close their account at the organisation too.

A request of somebody who is known costs nothing more. For somebody unknown it is one short query, and one row for each person however often they come.

### People who leave

When somebody leaves, their employer closes the account at the organisation's own sign-in. Here nothing has to be done (`src/core/identity/leavers.py`), because people who came in through a provider have to pass it again:

- **After `signin.provider_hours`** (24) the Coordinator answers their requests with the 401 of RFC 9470, as for [steps that need a recent sign-in](#steps-that-need-a-recent-sign-in). In the browser a session of Keycloak ends after 10 hours anyway. The Launcher signs the person out and says why.
- **After `keys.pause_days`** (7) without a sign-in, their own API keys pause: 403 with the reason. They work again after the next sign-in. Service accounts are not affected.
- **A password here is no way around it.** As long as the provider is on, somebody who has come in through it is refused with a password of this Coordinator (403). An owner isn't, as the way back in when the provider is away. So an owner who leaves has to be closed here by hand.
- **Quicker by hand:** *People, Close account* counts for the next request.

Keycloak puts the provider into the access token (`identity_provider`, from the note of the session) beside `auth_time`. The Coordinator keeps both with the person's identity and writes them once per sign-in. The rule costs a request of a person about 1.2 ms and one with an API key about 0.9 ms, measured with a million people.

## Roles on the administration routes

| Route | Service key | Signed in: role needed |
|---|---|---|
| `GET /operational-mode`, `GET /node-policy`, `GET /inference-providers`, `GET /router-policy`, `GET /model-rules`, `GET /model-rules/changes`, `GET /recovery-kit`, `GET /jobs`, `GET /jobs/{name}/runs`, `GET /settings`, `GET /working-hours`, `GET /inference/engines`, `POST /inference/route-preview` | yes | admin, operator or auditor |
| `GET /audit` | yes | admin or auditor |
| `/files` | yes, with the header `X-NETTRADES-Workspace` | any, as a member of the workspace; no role opens another workspace's files |
| `PUT /operational-mode`, `PUT /settings/{key}`, `PUT /working-hours`, `PUT /jobs/{name}`, `PUT /node-policy`, `PUT /router-policy`, `PUT`/`DELETE /model-rules/{scope}`, provider register/enable/disable/delete | yes | admin |
| `POST /inference-providers/{name}/test`, `GET`/`POST /nodes/enrolment-tokens`, `POST /nodes/enrolment-tokens/{id}/revoke`, `POST /nodes/{node_key}/revoke`, `POST /jobs/{name}/run` | yes | admin or operator |
| `GET /rpc-clusters`, `GET /rpc-clusters/{id}` | yes | admin, operator or auditor |
| `POST`/`PATCH`/`DELETE /rpc-clusters`, `PUT /rpc-clusters/{id}/members` | yes | admin |
| `GET /identity/people`, `GET /identity/invitations` | yes | admin or auditor |
| `GET /identity/providers` | yes | admin or auditor |
| `PUT`/`DELETE /identity/providers/{kind}`, `PUT /identity/providers/{kind}/state`, `PUT /identity/providers/{kind}/joining`, `POST /identity/join-requests/decide` | yes | admin |
| `GET /identity/join-requests` | yes | admin or auditor |
| `POST /identity/invitations`, `DELETE /identity/invitations/{id}`, `POST /identity/invitations/{id}/password`, `/mail` and `/link`, `PUT /identity/people/{id}/roles`, `POST /identity/people/{id}/disable`, `/enable` and `/password` | yes | admin; for an owner, an owner |
| `POST /identity/invitations/accept` | no (401) | nobody needs a role: a valid sign-in and the link |
| `/review-fields` | yes | any for the list; admin for the rest |
| `/reviews` | no (403) | any, for [their own questions and those they are asked](expert-review.md) |
| `GET /workspaces`, `GET /workspaces/{id}/members` | yes | admin or auditor; the administrator of a workspace for that one |
| `POST /workspaces`, `PUT /workspaces/{id}`, `POST /workspaces/{id}/archive` and `/restore` | yes | admin |
| `GET /workspaces/{id}/candidates`, `PUT`/`DELETE /workspaces/{id}/members/{person}` | yes | admin; the administrator of a workspace for that one |
| `GET /groups`, `GET /groups/{id}/people`, `GET /identity/people/{id}/access` | yes | admin or auditor |
| `POST /groups`, `PUT`/`DELETE /groups/{id}`, `PUT`/`DELETE /groups/{id}/workspaces/{workspace}`, `PUT /identity/people/{id}/groups` | yes | admin |
| `GET /identity/service-accounts` | yes | admin or auditor |
| `POST /identity/service-accounts`, `POST /identity/service-accounts/{id}/disable` | yes | admin |
| `GET /identity/me` | no (403) | any |
| `GET /identity/applications/grafana`, with a token for Grafana only | no (403) | admin, operator or auditor: [what they are in Grafana](monitoring.md#who-may-do-what-there) |
| `POST /mcp`, with a token for the [MCP server](mcp-server.md) only | yes, and application keys | any, in a workspace they are a member of |
| `GET /v1/models`, `POST /v1/chat/completions`, `POST /v1/responses`, `POST /v1/messages`, `POST /v1/messages/count_tokens`, `POST /runs` | yes, and application keys | any, in a workspace they are a member of |
| `POST /application-keys`, `GET /application-keys`, `POST /application-keys/{id}/revoke` | yes | any, for their own keys; admin for every key and for service accounts' keys; auditor lists every key. With `keys.people_may_make` off, only an admin makes keys |

`owner` holds every role. The service key keeps working for service-to-service calls until ADR-044's service identities replace it. A token sent to any other route is refused (401): the middleware lets a JWT through only to routes that declare `require_principal`, or `require_access` with `people=True`.

Change records name the principal ID (`changed_by`), or `service` for the service key. A program that uses the service key, such as the Launcher, says for whom it works: the header `X-NETTRADES-On-Behalf-Of` holds the person's name (UTF-8, percent-encoded, at most 120 characters), and the record says `service:<name>`. Only the service key may send it; with an access token the answer is 403, because the token already says who it is.

Every administration route answers **403** to an application key (`ntk_c_...`), whether the key is valid or not. Application keys work only on the public routes (see [Application keys](application-keys.md)).

## Steps that need a recent sign-in

A session lasts for hours, and a computer can be left alone. So the most sensitive steps also need a sign-in of the last 15 minutes (ADR-034, decision 8; #571):

- every change of accounts, roles, passwords, invitations and service accounts
- making and stopping application keys
- connections to business systems, somebody's own access to one, the mail server and its sender, adding or removing an inference provider
- enrolment tokens for NODEs, removing a NODE, letting a WireGuard device in or out
- letting somebody read other people's conversations, and downloading the [rated answers](expert-review.md#examples) that people let administrators read

Whoever signed in longer ago is asked to **confirm that it's them**. The sign-in page opens in a window of its own and asks for the password, and for the second factor if they have one. After that the same step goes on: nothing is typed twice. Looking at anything else never needs it.

How long is the setting `signin.recent_minutes`, from 5 minutes to 8 hours. Changing it needs a recent sign-in too.

How it works:

1. A route declares it: `require_principal("admin", recent=True)`. The list is in `test_recent_sign_in.py`, so none is lost by accident.
2. Keycloak puts the time of the sign-in into the access token (`auth_time`). The Coordinator compares it with the setting. It doesn't ask Keycloak.
3. Too long ago, or not known: 401 with the challenge of [RFC 9470](https://www.rfc-editor.org/rfc/rfc9470), `error="insufficient_user_authentication"` and `max_age`. An ordinary 401 means that the sign-in has ended.
4. The page shows the question (`launcher/confirm-person.js`, for the web pages and the Launcher). The sign-in asks Keycloak with `prompt=login`. Only the same person counts. The web session gets a new number and the old one ends; the Launcher's session goes on with new tokens.
5. The same request is sent once more.

A program of your own that acts for a person does the same: at this challenge, it sends them to sign in with `prompt=login` and repeats the request. The service key has no time of a sign-in. It keeps working, for programs and for recovery.

**With your organisation's own identity provider behind Keycloak:** Keycloak passes the question on, and that provider decides what it asks. Check that it asks for the password again when `prompt=login` arrives.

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
   - clients `nettrades-api` (the audience), `nettrades-ui` (confidential, PKCE), `nettrades-launcher` (public, PKCE, loopback redirects), `nettrades-grafana` (public, PKCE; its tokens open one route only and carry no name or address), `nettrades-people` ([the accounts of people](#people-invitations-and-roles)) and `nettrades-providers` ([the organisation's own sign-in](#the-organisations-own-sign-in));
   - anonymous client registration refused.
3. It creates the **break-glass administrator** `nettrades-break-glass`. Its password is stored in OpenBao *before* the account exists, so it can't be lost.
4. It deletes the temporary administrator.
5. It stores three client secrets in OpenBao, and each in a file (0600) that only the service using it mounts: `nettrades-ui` in `deploy/docker/secrets/ui/` for the web interface, and `nettrades-people` and `nettrades-providers` in `deploy/docker/secrets/people/` for the Coordinator.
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
| `NETTRADES_KEYCLOAK_URL`, `NETTRADES_PEOPLE_SECRET_FILE` | Keycloak on the internal network, and the file with the secret of `nettrades-people`. Without them no accounts are made for invited people |
| `NETTRADES_PROVIDERS_SECRET_FILE` | The file with the secret of `nettrades-providers`. Without it no own sign-in can be connected |
| `NETTRADES_ID_HOST` | The host of the sign-in pages (see above) |
| `NETTRADES_WEB_URL` | The web interface's own address, `https://<domain>`. Another address leads there to sign in, and an invited person is told it |
| `NETTRADES_OIDC_INTERNAL_URL` | Web interface: the realm on the internal network |
| `NETTRADES_UI_CLIENT_SECRET_FILE` | Web interface: the file with its client secret |
| `NETTRADES_SESSIONS_URL` | Web interface: the Valkey for the sessions. Unset: in memory, for development |
| `KEYCLOAK_ADMIN_PORT` | Host port of the admin console on 127.0.0.1 (default 8081) |
