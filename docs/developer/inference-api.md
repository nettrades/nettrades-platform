# Inference API (OpenAI-compatible)

The Coordinator serves the OpenAI Chat Completions API from the organisation's own computing (#26, ADR-032). An application that works with OpenAI works here with two changes: the base URL and a NETTRADES application key.

```python
from openai import OpenAI

client = OpenAI(base_url="https://<domain>/api/v1", api_key="ntk_c_...")
reply = client.chat.completions.create(
    model="qwen3-0.6b",
    messages=[{"role": "user", "content": "Hello"}],
)
```

The NODE daemon serves the same routes, with the same contract, on one computer. The Coordinator's routes serve the whole organisation.

## Routes

| Route | Scope | |
|---|---|---|
| `POST /v1/chat/completions` | `inference` | Streamed (`"stream": true`, server-sent events) or not |
| `GET /v1/models` | `models:read` | The models this Coordinator can serve now and the caller's workspace may use, in the OpenAI list shape. `default_model` is the one that answers a request without a model name, or `null` when it isn't known (#449) |

Both take an [application key](application-keys.md) with the scope, sent as `Authorization: Bearer` or `X-API-Key`. The key's workspace and quotas apply. The service key also works, for services inside the Coordinator. So does the access token of [somebody who is signed in](identity.md), which is how the web chat asks. The request then runs in the workspace named in `X-NETTRADES-Workspace`, in the person's only one, or in the organisation's default one.

Every answer carries `X-Request-Id`, the ID of the request's record, and `Server-Timing` with the router's own time in milliseconds (`route;dur=0.34`).

## Where a request runs

The model is the one the request names, unless the administrator's [rule](model-rules.md) says otherwise. The [AI Router](ai-router.md) then decides (#250, #435):
1. This Coordinator's NODEs serve the request, when they have the model and are free and quick enough.
2. Otherwise the [RPC cluster](rpc-clusters.md) that is started, or a registered data-centre engine (#180), the quickest first. An engine is used only for its own models, and a registered one only up to its data-class ceiling.
3. If an engine fails before it has sent any of its answer, the next one is asked.
4. With nothing qualifying, the answer is 503 with `Retry-After: 30`. When nothing here has the model at all, it is 404.

Without a model name, the [installation's default](model-rules.md#when-a-request-names-no-model) answers, for example the model of the RPC cluster while one is started.

An external API or the marketplace is never used on this path. With the model `auto`, the router also chooses the model, from the administrator's list.

The **data class** (ADR-037) comes from the `X-NETTRADES-Data-Class` header. A missing or unknown value means `network`, the most restricted class, so a request without one never reaches an engine that is not cleared for it.

The local endpoint is `LLM_BASE_URL`, else `OPENAI_BASE_URL`, else the `llama-cpp` service (`http://llama-cpp:8080/v1`), with `DYNAMO_API_KEY` when set. It is also checked against the operational mode.

## What is sent on

- **Request:** the body is passed on unchanged, to the chosen endpoint only, with that endpoint's own key. No text in it is filtered or replaced (#447), with one addition: a streamed request also asks the engine for the number of tokens (`stream_options.include_usage`), and the caller gets that last event only when they asked for it themselves. Also, the model's name is filled in when it is another one than in the body, and the temperature and seed when the administrator's [rule](model-rules.md) sets them. The caller's key, cookies and other headers never go further, and redirects are not followed.
- **Answer:** the engine's answer comes back unchanged, and streamed chunks are passed on as they arrive. The engine's key never reaches the caller.
- **Waiting:** if no engine has begun a streamed answer after 10 seconds, the answer's headers are sent. A comment line (`: waiting for the model`) then follows every 15 seconds, so that nothing in between closes the connection. OpenAI clients skip comment lines.

## Who answers

A person who is signed in can let the model have [what they wanted to be remembered](memory.md#in-an-answer) (#282): `"nettrades": {"memory": true}`.

A request can ask which model answers and where it runs (#620): `"nettrades": {"answered_by": true}`. The answer then has `{"nettrades": {"answered_by": {"model": "qwen3-0.6b", "where": "own_computers"}}}`: beside the answer, or, when it is streamed, in an event of its own before the first piece, with empty `choices`.

- `own_computers`: a NODE of this Coordinator, or its RPC cluster.
- `registered_engine`: an engine in a data centre that the administrator [registered](ai-router.md). Its name isn't said.

`model` is `null` when the engine's own default model answers; the engine's answer then names it.

Without the question, the answer has only what OpenAI's has. The Launcher's chat asks it, and shows it under each answer.

## Answers

| Status | When |
|---|---|
| 200 | The engine's answer |
| 401, 403, 429 | The key: missing or invalid, without the scope, over quota ([Application keys](application-keys.md)). It is checked before the body is read |
| 403, code `model_not_allowed` | The administrator's [rule](model-rules.md) refuses the model; the message says what to ask for |
| 404, code `model_not_found` | Nothing here has the model: no NODE, no cluster, and no registered engine, not even one that is switched off, and the administrator's rule doesn't name it either. The message names up to ten models to ask for. Asking again doesn't help |
| 413 | The body is larger than 32 MB (`NETTRADES_MAX_CHAT_BODY_MB`). Pictures count as the base64 text they are sent as |
| 422 | A bad body, checked before anything is sent: not a JSON object; no messages or more than 2048; a message without a known role (`system`, `developer`, `user`, `assistant`, `tool`, `function`); content that is not text or a list of parts; a model name with unsafe characters; `stream` not a boolean; `max_tokens`, `max_completion_tokens` or `n` not a positive whole number. Also when no model of the `auto` list can take the request |
| 400–499 | The engine refused the request; its own message, shortened to 500 characters. For 429, with the engine's `Retry-After` |
| 502 | The engine failed, could not be reached, or refused the Coordinator's own key. No engine internals are shown |
| 503 | No engine may serve the request now; the RPC cluster that has its model is loading it, waits for computers, or has just broken; or the Coordinator has just started and doesn't know the rules for the models yet. With `Retry-After: 30`. The code `cluster_recovering` means that the cluster is expected back by itself: ask again |
| 504 | The engine did not answer in time: ten minutes in all for an answer that is not streamed, two minutes between two pieces of a streamed one |

The router tries other engines first ([when an engine fails](ai-router.md#when-an-engine-fails)); an error here is the last engine's.

Errors are in the OpenAI shape: `{"error": {"message", "type", "code"}}`. Once a streamed answer has begun, an error arrives as an event in that shape, and there is no `[DONE]`.

## Records

When a request ends, it writes one row in `nettrades_inference_request` (migrations 0014, 0017, 0020 and 0045):
- **who:** the key ID, its owner and workspace;
- **what and where:** the model asked for and the one that answered (`served_model`), where it ran (`local`, `cluster`, or `provider` with the engine's name), how many engines were tried (`attempts`), and the data class;
- **outcome:** whether it was streamed, the status (`ok`, `engine_error`, `interrupted`, `no_placement`) and the HTTP status;
- **usage:** the token counts the engine reports, or an estimate when it reports none (`usage_estimated`), the router's own time in microseconds (`route_us`), the time to the first streamed chunk, and the duration.

**When the caller leaves** before the answer is complete, the engine stops working on it, streamed or not. The record says `interrupted`, with HTTP status 499 when nothing had been sent. What was used until then still counts, as an estimate.

No row holds the prompt, the answer or a key, and neither does the service log. Inside one workspace (`tenancy.workspace_scope`), sessions read only that workspace's rows.
