# AI Router

The AI Router decides, for every request, which engine answers it. An **engine** is one of these:

- this Coordinator's NODEs;
- the [RPC cluster](rpc-clusters.md) that the administrator has started: one model, split across several computers;
- the organisation's [computers that answer for others](node-architecture.md#computers-that-answer-for-the-organisation-611): each has a whole model loaded, and all of them together are one engine, "Computers";
- a [registered data-centre engine](inference-providers.md) (NVIDIA Dynamo, vLLM, SGLang or any OpenAI-compatible server).

The router picks by measured speed and load, asks the next engine when one fails, and can choose the model itself. [Who chooses the model](model-rules.md#who-chooses-the-model) explains what the administrator decides, and what each kind of engine can do.

It serves the [inference API](inference-api.md), the supervisor graph and every agent in it (#250, #435, #437, ADR-045). It never uses the GPU marketplace or an external API, in any mode.

## How an engine is chosen

**First, what is allowed.** An engine may serve a request only if all of this is true. No setting and no measurement can widen it.
- It has the model: the one the request names, or the one the administrator's [rule for the models](model-rules.md) puts in its place. A different model is never used silently (ADR-007).
- Its data-class ceiling allows the request's data class (ADR-037).
- The operational mode allows its address.
- It is enabled, and passed its last test.

The Coordinator asks the NODEs' engine every five seconds which models it has. If the engine can't say, list them in `NETTRADES_LOCAL_MODELS`.

**Then, the order.** The engines that are left are tried in this order:

| | Engine | Why |
|---|---|---|
| 1 | The one that answered the previous turn | It still holds the conversation's cache. It keeps its place while it is expected to begin within the wait target, and has at most twice as many requests in flight as another engine (fewer than four never count) |
| 2 | The NODEs, when free and quick enough | They are the organisation's own computers and cost nothing extra. *Free*: fewer than `NETTRADES_LOCAL_QUEUE_TARGET` requests in flight. *Quick enough*: expected to begin within the wait target |
| 3 | The registered engines, the RPC cluster and the computers that answer for others, and NODEs that are free but slower than the target | The shortest expected time first |
| 4 | The NODEs, the RPC cluster and the computers when busy | The request waits there. The cluster is busy when all its places are taken (4 by default), the computers when none that has the model is free |
| 5 | Engines that have just failed | The one whose rest ends soonest first. They are tried when nothing else is left |

If nothing may serve the request, the answer is 503 and says why.

**A cluster that is away is said.** While its computers load the model, or some are missing, the cluster can't answer. If no other engine has the model, the request gets 503 with `Retry-After`, and the message says what the caller is waiting for. A smaller model never answers in its place (ADR-007), unless the request asks for it by name or the administrator has left the choice to [`auto`](#the-model-auto).

## What is measured

For each engine and model, the router measures the requests it sent itself:
- **the time to the first token**, apart for short, medium, long and very long prompts;
- **the time per token** while the answer is written;
- **the requests in flight.**

The expected time combines them: an engine measured with two requests in flight is expected to take longer with ten.

- **Slower counts at once.** An engine that slows down gets less work after the first slow answer.
- **Faster counts step by step**, so one lucky answer changes little.
- **Old measurements fade**, so an engine that was slow for a moment is tried again after a while. They fade to its usual speed.
- **A new engine gets a chance early**, because nothing is known about it.

**The usual speed** is the time per token of the last seven days (`usual_speeds()` in `engine_stats.py`, #966). So an office with a question now and then doesn't ask its slowest computer as often as its fastest, and a restart loses nothing that matters. It comes from the sums of [how much the models are used](usage.md), which are there anyway: only complete answers count that an engine wrote with nothing else to do, or else the engine with the most work would look slow. An engine that got faster is found out at its next answer, because a faster measurement counts more than the usual speed. One that had no work for seven days counts as new.

The measurements of the moment live in memory: each replica of the service measures for itself. The usual speeds are read at the start and every ten minutes; if they can't be read, the router goes by what it measures itself. No content is kept. To recognise a conversation's next turn, the service remembers a number made from its model, caller and first messages for ten minutes. For the computers that answer for others it is an hour, without the caller (`same_engine.py`; [which computer gets a question](node-architecture.md)).

## When an engine fails

The next engine of the order is asked, as long as the first one has not sent any of its answer. The caller notices nothing but the delay.

| What happened | The next engine is asked | The engine rests |
|---|---|---|
| It can't be reached, or breaks the connection | yes | yes, with all its models |
| It is overloaded or broken (408, 425, 429, 5xx), or its answer is empty or not valid | yes | this model |
| It does not begin a streamed answer in time | yes | this model |
| It refuses the Coordinator's key (401, 403) | yes, after one more try if OpenBao has a new key | this model |
| It doesn't have the model (404) | yes | this model |
| The conversation is too long for it | yes, another engine may have more room | no |
| It refuses the request itself (any other 4xx) | no, the caller gets the engine's message | no |

- **Resting:** 5 seconds after the first failure, then twice as long each time, up to a minute. An engine that sends `Retry-After` rests that long, up to five minutes. Its next good answer ends the rest.
- **An answer that has begun is never started again** on another engine (ADR-007). The caller gets the part that arrived and an error.
- **When the RPC cluster breaks and no other engine has its model,** the caller gets 503 with `Retry-After: 30` instead of 502: the cluster starts again by itself. OpenAI's clients then try again on their own.
- **Every attempt is checked again** just before it is sent. An engine that was disabled a moment ago is not asked, and a stricter operational mode applies at once.

## The model "auto"

A caller can ask for the model `auto`. It stands for a list the administrator makes, the best model first. The router takes the first model that can begin within the wait target. If none can, it takes the fastest.

It chooses among the models that are loaded. No engine loads another model for a request, so a model that nothing serves now is passed over, and one whose RPC cluster is away too. That makes `auto` the setting for an organisation whose work has to go on while a cluster is away: put the cluster's model first and a model of another engine after it.

The list is edited in the panel [Which model answers in your organisation?](model-rules.md#deciding-it-on-the-screen), or on the API (`PUT /router-policy`). An administrator's [rule](model-rules.md) can narrow it, for everyone or for one workspace. `auto` then stands only for the models the rule allows.

Models that can't take the request are left out: when it has pictures or tools the model can't handle, or is longer than the model's context. For the RPC cluster the router knows both from the running engine, because the longest conversation depends on the computers that are in it now. If no model fits, the answer is 422 and says why.

`GET /v1/models` lists `auto` once a model of the list is served. Without a list, `auto` is the [default model](model-rules.md#when-a-request-names-no-model). The model that answered is in the engine's answer and in the request's record (`served_model`).

## Settings

The administrator sets the routing policy. It applies at once, and at other replicas of the service within about five seconds. Every change is recorded with who made it.

| Setting | What it does | Default | Allowed |
|---|---|---|---|
| `failover` | Ask the next engine when one fails | `true` | |
| `max_attempts` | The most engines one request tries, the first one included | 3 | 1–5 |
| `wait_target_ms` | How long the first token may take before other engines go first | 2000 | 100–60000 |
| `first_token_limit_seconds` | How long an engine may take to begin a streamed answer while another one is left to try | 60 | 1–600 |
| `auto_models` | The list for `auto`. Each entry has `model`, `images`, `tools` and `context_tokens` (`null`: not checked) | empty | 20 models |

`NETTRADES_LOCAL_QUEUE_TARGET`, `NETTRADES_LOCAL_MODELS` and `NETTRADES_DEFAULT_MODEL` are [environment variables](environment-variables.md).

## API

These routes need the service key or a signed-in person with the role. Application keys never reach them, so callers learn neither the engines' names nor how they are chosen.

| Route | Role | |
|---|---|---|
| `GET /router-policy` | admin, operator, auditor | The settings, who changed them last, and the models of the list that nothing serves now |
| `PUT /router-policy` | admin | Change them; every setting is needed |
| `GET /inference/engines` | admin, operator, auditor | Each engine's state, load and measurements. `kinds` says what each kind of engine can do with models |
| `POST /inference/route-preview` | admin, operator, auditor | What would happen to a sample request. Nothing is sent to an engine |

```bash
curl -sS -X PUT https://coordinator.example/api/router-policy \
  -H "Authorization: Bearer $LANGGRAPH_API_KEY" -H 'Content-Type: application/json' \
  -d @- <<'EOF'
{
  "failover": true,
  "max_attempts": 3,
  "wait_target_ms": 1500,
  "first_token_limit_seconds": 30,
  "auto_models": [
    {"model": "llama-3.1-70b", "images": false, "tools": true, "context_tokens": 128000},
    {"model": "qwen3-0.6b", "images": false, "tools": true, "context_tokens": 32000}
  ]
}
EOF
```

The **preview** answers "where would this go, and why not there?". A sample has `model`, `data_class`, `prompt_tokens`, `answer_tokens`, `images` and `tools`. To see the effect of something else, add an operational mode (`mode`), a workspace (`workspace_id`), or a [rule for the models](model-rules.md) that is not saved yet (`rule`). All are optional.

```bash
curl -sS -X POST https://coordinator.example/api/inference/route-preview \
  -H "Authorization: Bearer $LANGGRAPH_API_KEY" -H 'Content-Type: application/json' \
  -d '{"model": "llama-3.1-70b", "data_class": "organisation", "prompt_tokens": 6000}'
```

```json
{
  "mode": "sovereign",
  "mode_name": "100% Sovereign AI",
  "data_class": "organisation",
  "rule": {"scope": "organisation", "choice": "any", "saved": true},
  "replaced": "",
  "settings": {},
  "order": [
    {"engine": "dc1", "model": "llama-3.1-70b", "state": "ready",
     "reason": "no NODE serves model 'llama-3.1-70b'",
     "first_token_ms": 310, "answer_ms": 4120, "tried": true}
  ],
  "excluded": [
    {"engine": "dc2", "model": "llama-3.1-70b", "reason": "it failed its last test"},
    {"engine": "NODEs", "model": "llama-3.1-70b",
     "reason": "no NODE serves model 'llama-3.1-70b'"}
  ],
  "refusal": null
}
```

`replaced` says why another model than the one asked for would answer, and `settings` what every answer is written with.

## Speed

The numbers are the router's own time: how long it takes to decide and to send the request on. The time until the first word of an answer is the engine's; `wait_target_ms` is the target for that.

A decision reads only memory. The registered engines, their keys, the settings, the rules for the models and the operational mode are read every five seconds in the background, the RPC cluster's state every second, and the connections to the engines stay open.

| Measured (24-thread desktop, December 2026) | Median | 99 of 100 |
|---|---|---|
| The decision, with 100 engines for one model | 0.4 ms | 0.5 ms |
| The router's whole part of a request: 30 callers at once, three engines over TLS, one of them killed and started again | 0.3 ms | 3.6 ms |

- **For one request:** the `Server-Timing` header (`route;dur=0.34`, in milliseconds) and `route_us` in its record.
- **For all requests:** the metric `nettrades_route_seconds`.
- A test fails if 99 of 100 decisions take 5 ms or more.

If the database or OpenBao can't be reached, routing goes on with what it knows: the engines for a minute, their keys for up to five minutes. An operational mode that can't be read counts as 100% Sovereign AI.

## Metrics

Prometheus reads them from `/metrics` inside the stack; the gateway doesn't pass that path on. There is no label for a person, a key or a model.

| Metric | Labels | |
|---|---|---|
| `nettrades_route_seconds` | | The router's own time |
| `nettrades_inference_requests_total` | `engine`, `outcome` | Requests by result: `ok`, `engine_error`, `interrupted`, `no_placement` |
| `nettrades_inference_first_token_seconds` | `engine` | Time to the first piece of a streamed answer |
| `nettrades_inference_duration_seconds` | `engine` | Time to the end of an answer |
| `nettrades_inference_tokens_total` | `engine`, `kind` | Tokens read (`prompt`) and written (`completion`) |
| `nettrades_engine_failures_total` | `engine`, `why` | Failed attempts |
| `nettrades_inference_failovers_total` | | Requests another engine took over |
| `nettrades_engine_requests_in_flight` | `engine` | Requests at the engine now |
| `nettrades_engine_resting` | `engine` | 1 while it, or a model at it, rests |

## Not built yet

- **Single NODEs.** All NODEs count as one engine, behind one local endpoint. Choosing between NODEs that each hold the model (ADR-024) comes next.
- **External AI providers in Cloud mode** (ADR-045 decision 7) and **the GPU marketplace in Hybrid Mode** (#292).
- **Priority classes, budgets and time windows** (ADR-045 decisions 5 and 6).

## Code

| File in `src/core/` | |
|---|---|
| `placement.py` | The decision, and what it reads |
| `engine_stats.py` | The measurements and the rest after a failure |
| `engine_errors.py` | What counts as a failure, and what the caller sees |
| `router_policy.py` | The settings (migration 0017) |
| `model_rules.py` | Which model may answer ([rules](model-rules.md), migration 0019) |
| `router_metrics.py` | The metrics |
| `rpc_scheduler.py` | Whether the RPC cluster can answer now (`running()`) |
| `node_work.py` | The computers that answer for others: who waits, and passing questions and answers on |
| `same_engine.py` | Who answered a conversation last |
| `going_on.py` | What to ask another computer when one goes in the middle of an answer |
| `engine_kinds.py` | What each kind of engine can do with models |
| `inference_api.py`, `routes/inference.py` | Sending a request and passing the answer on |
| `routes/routing.py` | The administrator's routes |
