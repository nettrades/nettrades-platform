# Data-centre inference providers (NVIDIA Dynamo, vLLM, SGLang)

An organisation with its own data centre can register its inference engines on
the Coordinator: NVIDIA Dynamo, vLLM, SGLang or any OpenAI-compatible server.
They count as the organisation's own computing (ADR-045 decision 8), so they
serve in every operational mode, including **100% Sovereign AI** 🔴.

The code is `src/core/inference_providers.py`, with the tables of migration
`0006_inference_provider.sql` and the routes under `/inference-providers`.

## The engine must be behind a gateway that checks an API key

Dynamo's frontend, like vLLM's and SGLang's OpenAI servers, has no client
authentication of its own. The Coordinator therefore talks to an engine only
through a gateway that requires an API key, and it checks this when you
register the engine. Registration is refused unless:

1. `GET /v1/models` without a key answers `401` or `403`;
2. `GET /v1/models` with a made-up key answers `401` or `403` too;
3. `GET /v1/models` with the key lists every model you register;
4. one short chat completion with the key succeeds.

The endpoint must be `https`. The Coordinator never follows a redirect, so the
key is only ever sent to the endpoint you registered.

### Example: nginx in front of Dynamo

Any gateway that checks keys works: an API gateway, a service mesh, or nginx.
A minimal nginx site, on a host the Coordinator can reach:

```nginx
# /etc/nginx/conf.d/nettrades-keys.conf (owner root, mode 0600):
#   "Bearer <the key you give the Coordinator>" 1;
map $http_authorization $nettrades_key_ok {
    default 0;
    include /etc/nginx/conf.d/nettrades-keys.conf;
}

server {
    listen 443 ssl;
    server_name gateway.dc1.example;
    ssl_certificate     /etc/nginx/tls/gateway.crt;
    ssl_certificate_key /etc/nginx/tls/gateway.key;

    location /v1/ {
        if ($nettrades_key_ok = 0) { return 401; }
        proxy_set_header Authorization "";   # the engine doesn't need it
        proxy_pass http://dynamo-frontend:8000;
        proxy_buffering off;                  # streaming answers
        proxy_read_timeout 600s;
    }

    location / { return 404; }
}
```

Keep the engine's own port (`8000` above) reachable only from the gateway, for
example with a firewall rule or a Kubernetes NetworkPolicy.

## Where the key is kept

The key is stored in OpenBao at `secret/nettrades-providers/<name>`, together
with the endpoint it belongs to. It is never stored in the Coordinator
database, returned by the API, or logged.

- **A key goes only to its own endpoint.** The Coordinator checks this each
  time it reads the key.
- **In memory** the Coordinator holds the keys of enabled engines for at most
  five minutes, so that a request doesn't wait for OpenBao. It forgets a key
  within seconds when its engine is disabled, removed or moved.

- `scripts/init-openbao.sh` creates a separate **provider token**, at
  `deploy/docker/secrets/provider/openbao_provider_token`. It can create, read
  and delete only `secret/nettrades-providers/*`.
- The token is mounted only into `langgraph-server` (the Coordinator), as
  `OPENBAO_PROVIDER_TOKEN_FILE`.
- The `openbao-unseal` sidecar renews it daily. The services' own read-only
  token can't read provider keys.
- To replace the token: `scripts/init-openbao.sh rotate-provider-token`. The
  old token is revoked, and the Coordinator reads the new file on its next
  call.
- To change a provider's key: remove the provider and register it again. An
  engine that refuses a key gets one more try with the key as it is in OpenBao
  then, so a key replaced there is used at once.

Without the provider token, the provider routes answer `503`.

## Registering, testing and removing

All routes need the service key.

```bash
curl -sS -X POST https://coordinator.example/api/inference-providers \
  -H "Authorization: Bearer $LANGGRAPH_API_KEY" -H 'Content-Type: application/json' \
  -d @- <<'EOF'
{
  "name": "dc1",
  "kind": "dynamo",
  "endpoint": "https://gateway.dc1.example",
  "models": [{"name": "llama-3.1-70b", "identity": "meta-llama/Llama-3.1-70B-Instruct fp8"}],
  "data_class_ceiling": "network",
  "jurisdiction": "GB",
  "api_key": "<the gateway key>"
}
EOF
```

| Route | What it does |
|---|---|
| `GET /inference-providers` | The providers, with status and last test; never their keys |
| `POST /inference-providers` | Register, after the four checks above. `201`; `422` if a check fails; `409` if the name is taken |
| `POST /inference-providers/{name}/test` | Repeat the authenticated checks and record the result |
| `POST /inference-providers/{name}/disable` and `/enable` | Stop and start using it |
| `DELETE /inference-providers/{name}` | Remove it, then its key |

- **`kind`:** `dynamo`, `vllm`, `sglang` or `openai-compatible`.
- **`models`:** each model needs a `name`, exactly as the engine lists it in
  `/v1/models`, and an `identity` (ADR-045 decision 2: family and version,
  weights checksum and quantisation class).
- **`jurisdiction`:** the two-letter country code of the site.

Every change is recorded in `nettrades_inference_provider_change`, in the same
transaction as the change.

## Which requests a provider may serve

- **Its own models only.** A request for a model it doesn't list never goes
  to it.
- **Up to its data-class ceiling.** The ceiling is the most restricted of
  ADR-037's classes it may receive: `network`, `organisation`,
  `confidential-provider`, `trusted-provider`, `shareable`. It also takes
  every less restricted class after it.
  - A provider in this Coordinator's own data centre would usually have
    `network`.
  - One at another site of the organisation would have `organisation`, and
    never receives `network` work.
- **In the allowed jurisdictions**, when the request carries them.
- **Only while enabled and last tested OK.**

If no provider qualifies, the request fails loudly with the reason (ADR-007).
Nothing falls back to another destination.

A change applies at once, and at other replicas of the Coordinator within about
five seconds. A model can't be named `auto`: that name asks the
[AI Router](ai-router.md) to choose.

The hosts of registered providers count as the organisation's own in
`operational_mode.destination_of_url`, so the operational mode lets requests
reach them in 100% Sovereign AI.

## Where a general request runs

The [AI Router](ai-router.md) decides, for each request, whether the NODEs or
a registered engine serve it, and in which order the engines are tried (#250,
#435, ADR-045): the NODEs while they are free and quick enough, then the
quickest engine that qualifies by the rules above. If one fails, the next is
asked. The marketplace and external APIs are never used here.

The request's data class is one of ADR-037's names. The older names
(`restricted`, `confidential`, `internal`, `public`), an unknown name or no
class at all count as `network`, the most restricted class.

Only the provider's *name* is stored in the conversation state
(`inference_provider`), together with the data class. The key goes only into
the call to the provider's endpoint, and redirects are not followed. A NODE
never receives it.
