# Application keys

For people there is a [guide](../user/api-keys.md). The panels are in `launcher/keys-admin.js`: somebody's own keys on the web page `/keys` and in the Launcher under **Connect apps** (as the person who is signed in, never with the service key), and every key with the service accounts in the admin console and the Launcher.

Scripts, services and other applications call the Coordinator's public routes with an **application key** of their own (ADR-044, #179). A key belongs to one owner and one workspace, holds only the scopes it needs, and can be revoked at any time.

## The key

- A key looks like `ntk_c_` followed by 43 characters, for example `ntk_c_3q2Xb...`. `ntk_` is ADR-044's prefix; `c_` says the Coordinator issued it.
- The key is shown **once**, in the answer that creates it. The Coordinator keeps only its SHA-256 hash and its last 4 characters, so a lost key cannot be shown again: revoke it and make a new one.
- A NODE's local keys (`ntk_` without `c_`, #178) work only on that NODE. A Coordinator key works only on the Coordinator. No key works at both.

Send the key as `Authorization: Bearer <key>` or `X-API-Key: <key>`.

## Owners, workspaces and scopes

| | |
|---|---|
| Owner | A user makes keys for themselves. A key for a machine belongs to a **service account**, and an administrator makes it. |
| Workspace | Each key works in one workspace. The default workspace is used unless `workspace_id` names another. The owner must be a member of it. |
| Scopes | `agents` (the agent routes below), `inference` and `models:read` (the [inference API](inference-api.md)), `review` (the review queue), `mcp` and `documents:read` (the [MCP server](mcp-server.md)). |
| Expiry | `expires_in_days`, up to the setting `keys.max_days` (365). Without it, a key gets the longest time allowed. Only when the setting is 0 can a key have no end. |
| Quotas | Optional, `quota_per_minute` and `quota_per_day` (UTC). |

A key stops working at once when it is revoked, expires, its owner is disabled, or its owner leaves its workspace. Disabling the owner or removing them from the workspace also **revokes** the keys concerned, so adding the owner back does not bring an old key back to life.

## Routes that accept a key

| Route | Scope |
|---|---|
| `POST /invoke` | `agents` |
| `POST /threads`, `GET /threads/{id}/state`, `POST /threads/{id}/runs`, `POST /runs` | `agents` |
| `GET /assistants` | `agents` |
| `POST /v1/chat/completions` | `inference` ([Inference API](inference-api.md)) |
| `POST /v1/responses` | `inference` ([OpenAI's newer format](inference-api.md#the-openai-responses-format)) |
| `POST /v1/messages`, `POST /v1/messages/count_tokens` | `inference` ([Anthropic's format](inference-api.md#the-anthropic-messages-format)) |
| `GET /v1/models` | `models:read` |
| `POST /mcp` | `mcp`, and the scope of each tool ([MCP server](mcp-server.md)) |

These routes also accept the service key, for services inside the Coordinator. On the agent routes, a run started with a key is in the key's workspace, whatever the request body says. A thread is found only from the workspace that made it; any other workspace gets 404.

If a request sends `X-NETTRADES-Workspace` naming another workspace than the key's, it is refused.

**Administration routes refuse every application key with 403**, whether the key is valid or not. Administration needs a signed-in session ([Identity and sign-in](identity.md)).

## Answers

| Status | When |
|---|---|
| 401 | No key; an unknown, revoked or expired key; the owner disabled or no longer in the key's workspace. The answer does not say which. |
| 403 | The key lacks the route's scope; the request names another workspace; any application key on an administration route. |
| 429 | Over the quota per minute or per day. `Retry-After` gives the seconds until that window ends. |

## Managing keys

Signed in, through the Coordinator's API:

```bash
# Make a key (the answer holds "key" once)
curl -X POST https://<domain>/api/application-keys \
  -H "Authorization: Bearer <access token>" \
  -H "Content-Type: application/json" \
  -d '{"name": "Nightly report", "scopes": ["agents"], "expires_in_days": 90, "quota_per_minute": 60}'

# List keys: your own; an administrator or auditor sees every key.
# Also: ?q=report (name, owner or last 4 characters), ?ended=true, ?mine=true
curl https://<domain>/api/application-keys -H "Authorization: Bearer <access token>"

# Revoke one: its owner, or an administrator
curl -X POST https://<domain>/api/application-keys/<key_id>/revoke \
  -H "Authorization: Bearer <access token>" \
  -H "Content-Type: application/json" -d '{"reason": "no longer needed"}'
```

An administrator makes a key for a [service account](identity.md#service-accounts) by adding `"principal_id": "prn_..."`. A key for another person is refused: people make their own.

The list gives 20 keys at a time, the newest first, as `{"keys": [...], "next": "key_..."}`. Send `next` as `after` for the page that follows. A search looks at 2,000 matches of each kind at most and then says `many`. With a million keys, a page takes about 2 ms and the broadest search about 25 ms.

Lists never hold the key or its hash. They show the name, last 4 characters, scopes, expiry, quotas, `total_requests`, `last_used_at` and whether the key is revoked, with when, by whom and why.

## Before a key ends

The job `keys.ending` runs every six hours and writes one notification for each key: 14 days before its end, or for a key that lasts only some days, when a quarter of its time is left. The owner gets it. For a service account's key, the owners and administrators do. The mark `warned_at` and the notification are written in one transaction.

## Records

- `nettrades_application_key` holds the keys (migrations 0013 and 0034).
- `nettrades_application_key_change` holds one record per change (`create`, `revoke`), written in the same transaction, without the key or its hash.
- The service log names keys by `key_id` and last 4 characters only.
- Row-Level Security is forced on both tables. Work running inside one workspace (`nettrades_workspace_scope`) has no right to read them.
