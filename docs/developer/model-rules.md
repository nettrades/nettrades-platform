# Which model answers

The administrator decides which model answers in the organisation. Until then, people and applications choose any model that is served.

An organisation that needs consistent answers can answer everything with one model, for example the one trained on its own data. It can also offer a short list, or leave the choice to the [AI Router](ai-router.md).

There is one rule for the organisation. A workspace can have its own, which then counts in place of the organisation's. Application keys belong to a workspace, so they follow its rule.

## What a rule says

| Setting | Values | |
|---|---|---|
| `choice` | `any` | People and applications choose any model that is served. This is the start |
| | `listed` | They choose from the models of the rule |
| | `fixed` | The one model of the rule answers everything |
| | `auto` | The AI Router chooses for every request, from the administrator's list for [`auto`](ai-router.md#the-model-auto) |
| `models` | names | The models of a `listed` or `fixed` rule |
| `default_model` | a name, `auto` or `null` | The model of a request that names none. `null` means the installation's default (`NETTRADES_DEFAULT_MODEL`, or else the model the NODEs have loaded). Only `any` allows it |
| `other_models` | `refuse` | A request for another model is refused. The message says what to ask for |
| | `use_default` | The default model answers it. The answer names the model that wrote it, and the request's record has both names |
| `temperature`, `seed` | a number or `null` | When set, every answer is written with it, whatever the request says |

Choose `use_default` for existing applications that have another model's name built in. Choose `refuse` when a wrong name should be noticed.

## Examples

| The organisation wants | Rule |
|---|---|
| Only its own model | `fixed`, `models: ["acme-assistant@v3"]` |
| The same, as even as possible | also `temperature: 0` and a `seed` |
| A choice between two approved models | `listed`, both names, one of them as `default_model` |
| The router's speed, but only with approved models | `listed`, their names, `default_model: "auto"` |
| Another model for one department | a rule for that workspace |

## What a rule guarantees

- **A failure never changes the model.** When an engine fails, another engine with the same model is asked. When none is left, the answer is an error. Only where the rule leaves the choice to `auto` can another model of the list answer.
- **`auto` never leaves the list.** Under a `listed` rule it stands only for the rule's models.
- **Nothing is replaced silently** (ADR-007). See `use_default` above.
- **A new version waits for you.** A newly trained version has its own name (`acme-assistant@v4`, ADR-039) and answers only once you put it into the rule. Going back is one more change.
- **The NODEs get only what they have.** An engine with one model answers with it whatever name a request holds. So the Coordinator asks the NODEs' engine which models it has, and sends it no others.

## What one model does and does not give you

One model gives the same knowledge, quality and style. It does not always give the same words, not even with `temperature: 0` and a `seed`: a busy engine works on several requests at once, and tiny rounding differences can lead to another word ([measurements](https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/)).

Two engines that offer a model under one name must run the same build of it, with the same quantisation. The Coordinator records each engine's build (`identity`) but doesn't compare them yet (ADR-045 decision 2).

## Changing a rule

- **It applies at once,** and at other replicas of the service within about five seconds.
- **A slip of the pen is caught.** When nothing serves the rule's model, the change is refused with 409, because every request would be left without an answer. To prepare a rule before its engine runs, add `even_if_not_served=true`.
- **Try it first.** The [preview](ai-router.md#api) shows what a rule that is not saved yet would do with a sample request.
- **Every change is recorded** with who made it and the rule before and after. To undo one, set the earlier rule again.

If the database can't be reached, the last rules stay in force. Until the service has read them for the first time after a start, it answers nothing (503): there could be a rule.

## API

These routes need the service key or a signed-in person with the role. Application keys never reach them.

| Route | Role | |
|---|---|---|
| `GET /model-rules` | admin, operator, auditor | All rules, who changed them last, and the models that are served now |
| `PUT /model-rules/{scope}` | admin | Set the rule of `organisation` or of a workspace (its ID). Every setting is needed |
| `DELETE /model-rules/{scope}` | admin | Take a rule away: the workspace follows the organisation's again |
| `GET /model-rules/changes` | admin, operator, auditor | The last changes |

```bash
curl -sS -X PUT https://coordinator.example/api/model-rules/organisation \
  -H "Authorization: Bearer $LANGGRAPH_API_KEY" -H 'Content-Type: application/json' \
  -d @- <<'EOF'
{
  "choice": "fixed",
  "models": ["acme-assistant@v3"],
  "default_model": null,
  "other_models": "use_default",
  "temperature": 0,
  "seed": 1
}
EOF
```

A refused request gets 403 with the code `model_not_allowed`, in the OpenAI shape. `GET /v1/models` lists only what the caller's workspace may use.

## What follows the rules

| | |
|---|---|
| The [inference API](inference-api.md) | yes, by the key's workspace |
| The supervisor graph: classifying a request, the medical screening question, general answers | yes, by the thread's workspace |
| The older agents (`make_llm_for_track` in `src/core/tools/inference.py`) | not yet: they call their engine directly |
| The web chat | not yet: it calls the NODEs' engine directly |
| Chat on a NODE itself | not yet: the person at the computer chooses |

## Code

| File in `src/core/` | |
|---|---|
| `model_rules.py` | The rules and the decision (migration 0018) |
| `placement.py` | Applies them to every request it places, and asks the NODEs which models they have |
| `routes/model_rules.py` | The administrator's routes |
