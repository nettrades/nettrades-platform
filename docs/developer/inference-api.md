# Inference API (OpenAI and Anthropic formats)

The Coordinator serves the OpenAI Chat Completions API from the organisation's own computing (#26, ADR-032). An application that works with OpenAI works here with two changes: the base URL and a NETTRADES application key.

```python
from openai import OpenAI

client = OpenAI(base_url="https://<domain>/api/v1", api_key="ntk_c_...")
reply = client.chat.completions.create(
    model="qwen3-0.6b",
    messages=[{"role": "user", "content": "Hello"}],
)
```

Programs written for Claude's API work too: see [the Anthropic Messages format](#the-anthropic-messages-format).

The NODE daemon serves the same routes on one computer. The Coordinator's routes serve the whole organisation.

## Routes

| Route | Scope | |
|---|---|---|
| `POST /v1/chat/completions` | `inference` | Streamed (`"stream": true`, server-sent events) or not |
| `POST /v1/responses` | `inference` | The same in the [OpenAI Responses format](#the-openai-responses-format) (#823) |
| `POST /v1/messages` | `inference` | The same in the [Anthropic Messages format](#the-anthropic-messages-format) (#619) |
| `POST /v1/messages/count_tokens` | `inference` | About how many tokens a question in that format has |
| `GET /v1/models` | `models:read` | The models this Coordinator can serve now and the caller's workspace may use, in the OpenAI list shape. `default_model` is the one that answers a request without a model name, or `null` when it isn't known (#449) |

All take an [application key](application-keys.md) with the scope, sent as `Authorization: Bearer` or `X-API-Key`. The key's workspace and quotas apply. The service key also works, for services inside the Coordinator. So does the access token of [somebody who is signed in](identity.md), which is how the web chat asks. The request then runs in the workspace named in `X-NETTRADES-Workspace`, in the person's only one, or in the organisation's default one.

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

A person who is signed in can let the model have [what they wanted to be remembered](memory.md#in-an-answer) (#282): `"nettrades": {"memory": true}`. They can also put the question to [an assistant](agent-studio.md) that somebody built (#288): `"nettrades": {"assistant": "ast_..."}`, and ask in one of [their projects](projects.md#in-an-answer) (#281): `"nettrades": {"project": "prj_..."}`.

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

## The OpenAI Responses format

```python
reply = client.responses.create(model="qwen3-0.6b", input="Hello")
print(reply.output_text)
```

The base URL and the key are those of the first example on this page. The Coordinator rewrites the question as a chat completion before anything else is done with it, and the answer on its way out (`src/core/openai_responses.py`), so everything above applies unchanged and any engine can serve it. A record doesn't say which format the caller used.

**Nothing is kept.** Every answer says `"store": false`, whatever the question asked. So a question brings its whole conversation in `input`: send the items of the earlier answers back, and the results of the tools.

**What is supported:** streamed answers, function tools with several calls, pictures as `data:` addresses, `instructions`, `max_output_tokens`, `temperature`, `top_p`, and answers in JSON or that follow a schema (`text.format`). What the model thinks comes as an item of the type `reasoning`, when the model says it; items of that type that are sent back are not given to the model.

| In the question | What happens |
|---|---|
| `instructions`, and messages with the role `system` or `developer` | All of it comes first, as one message |
| Tools of another type than `function`, such as `web_search`, `mcp` or `custom` | Refused |
| `previous_response_id`, `conversation`, `prompt`, `background`, `moderation`, `nettrades` | Refused, because an answer without them would be another one |
| Files, and pictures by address or file ID | Refused: the Coordinator fetches nothing for a question |
| `store`, `reasoning`, `include`, `truncation`, `service_tier`, `prompt_cache_key`, `user`, and fields that aren't named here | No effect, and not sent on. `metadata` is only repeated in the answer |

An answer that reached `max_output_tokens` has the status `incomplete`. A tool call that was cut off there has it too: don't run it. A tool call that can't be read otherwise is an error. When an engine breaks in the middle of a streamed answer, the last event is `response.failed`. Errors have the same form and codes as above.

## The Anthropic Messages format

```python
from anthropic import Anthropic

client = Anthropic(base_url="https://<domain>/api", api_key="ntk_c_...")
reply = client.messages.create(
    model="qwen3-0.6b",
    max_tokens=1000,
    messages=[{"role": "user", "content": "Hello"}],
)
```

The base URL has no `/v1`: Anthropic's libraries add it. Only the form of the question and the answer is Anthropic's. The organisation's own models answer, and nothing is sent to Anthropic, so it works in every operational mode.

The Coordinator rewrites the question as a chat completion before anything else is done with it, and the answer on its way out (`src/core/anthropic_messages.py`). Everything above applies unchanged: the rules for models, the choice of the engine and of another one when it fails, quotas and records. Any engine can serve it. A record doesn't say which format the caller used.

**What is supported:** streamed answers, tool calls with several tools, pictures (base64), text documents and search results, `system`, `stop_sequences`, `temperature`, `top_p`, `top_k`, and answers that follow a JSON schema (`output_config.format`).

| In the question | What happens |
|---|---|
| `model` | A name from `GET /v1/models`, or `auto`. A Claude model's name isn't one of them: 404, with the names there are |
| `system`, and messages with the role `system` | All of it comes first, as one message. Many models read instructions only there |
| `tools` | Tools with an `input_schema`, which the caller runs. Tools of Anthropic's own service, such as `web_search_…` or `bash_…`, are refused |
| `tool_result` with `is_error` | The model reads `Error: ` before the text. Pictures of a result follow it in a message of their own |
| `thinking` | With `enabled` or `adaptive`, the answer has what the model thought, when the model says it. Otherwise it is left out. It doesn't change how long the model thinks. Thinking blocks that are sent back are not given to the model |
| Pictures and documents by address or file ID, PDF files | Refused: send the picture itself, or the text. The Coordinator fetches nothing for a question |
| `container`, `mcp_servers`, `thread`, `nettrades` | Refused, because an answer without them would be another one |
| `metadata`, `cache_control`, `service_tier`, `speed`, `inference_geo`, `output_config.effort`, `anthropic-version`, `anthropic-beta`, and fields that aren't in this table | No effect, and not sent on |

**The answer** names the model that answered. `stop_reason` is `end_turn`, `max_tokens`, `tool_use`, `refusal`, or `stop_sequence` where the engine says which one it was. While a model thinks and the caller didn't ask to read that, a comment line now and then keeps the connection open.

**A tool call that can't be read** is never passed on as a complete one. The answer is an error, or it ends with `max_tokens` when it was cut off there.

**Counting** gives an estimate, rather too many tokens than too few: a third of the text's bytes, and what a model's template writes around messages and tools. No engine is asked, because each model counts in its own way. The `usage` of an answer has the engine's own numbers.

**Errors** are in Anthropic's shape, with the status codes above, except that a bad body is 400: `{"type": "error", "error": {"type", "message"}, "request_id"}`. A code such as `model_not_found` is in `error.details.error_code`. The header `request-id` has the ID of the record. Anthropic's libraries raise their own exceptions and ask again after a 429 or a 5xx by themselves.

## Records

When a request ends, it writes one row in `nettrades_inference_request` (migrations 0014, 0017, 0020 and 0045):
- **who:** the key ID, its owner and workspace;
- **what and where:** the model asked for and the one that answered (`served_model`), where it ran (`local`, `cluster`, or `provider` with the engine's name), how many engines were tried (`attempts`), and the data class;
- **outcome:** whether it was streamed, the status (`ok`, `engine_error`, `interrupted`, `no_placement`) and the HTTP status;
- **usage:** the token counts the engine reports, or an estimate when it reports none (`usage_estimated`), the router's own time in microseconds (`route_us`), the time to the first streamed chunk, and the duration.

**When the caller leaves** before the answer is complete, the engine stops working on it, streamed or not. The record says `interrupted`, with HTTP status 499 when nothing had been sent. What was used until then still counts, as an estimate.

No row holds the prompt, the answer or a key, and neither does the service log. Inside one workspace (`tenancy.workspace_scope`), sessions read only that workspace's rows.
