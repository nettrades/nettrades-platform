# Which model answers

The administrator decides which model answers in the organisation, in the Coordinator's admin console or in the Launcher. Until then, people and applications choose any model that is served.

An organisation that needs consistent answers can answer everything with one model, for example the one trained on its own data. It can also offer a short list, or leave the choice to the [AI Router](ai-router.md).

There is one rule for the organisation. A workspace can have its own, which then counts in place of the organisation's. Application keys belong to a workspace, so they follow its rule.

## Deciding it on the screen

The panel **Which model answers in your organisation?** is in the admin console under **AI models**, and in the Launcher under **Settings** on a computer that administers a Coordinator. It is the same panel in both.

| Card | The rule's `choice` |
|---|---|
| 🎯 Always the same model | `fixed` |
| 📋 People choose from your list | `listed` |
| ⚡ The AI Router chooses | `auto` |
| 👥 People choose freely | `any` |

1. Pick a card. Below it are only the settings that belong to it. **What this means** says in sentences what the rule would do.
2. **Try it** shows what would happen to a sample request, for example one that names another model.
3. Press **Save**. Nothing changes before that. The rule applies from the next message.

- **For** chooses between everyone and one workspace. It appears once there is a second workspace.
- **The AI Router's list** (the models of `auto`, best first) is edited in the same place.
- **Less variation in the answers** sets the temperature and the seed for every request.
- **Earlier rules** lists who set which rule and when. **Use again** fills an earlier one in; Save puts it back in force.
- The panel asks before it saves a model that nothing serves now, for example a slip of the pen or a new version that doesn't run yet.
- When somebody else changed a rule in the meantime, nothing is overwritten: the panel shows the rule in force and keeps what was filled in.

## What people see

In the web chat, the menu at the top has only the models that the rule allows. The one marked **(default)** answers when a person chooses none, and is the rule's `default_model`. The line under each answer names the model that wrote it. When a rule changes while a page is open, it applies from the next message, and the page reads the new list.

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
| The same, with as little variation as possible | also `temperature: 0` and a `seed` |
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
- **A slip of the pen is caught.** When nothing serves the rule's model, the change is refused with 409 (`not_served`), because every request would be left without an answer. To prepare a rule before its engine runs, add `even_if_not_served=true`.
- **Two administrators don't overwrite each other.** Send the `version` that `GET /model-rules` gave (`?version=7`). If a rule was changed since, the answer is 409 (`changed_meanwhile`) and nothing changes.
- **Try it first.** The [preview](ai-router.md#api) shows what a rule that is not saved yet would do with a sample request.
- **Every change is recorded** with who made it and the rule before and after. To undo one, set the earlier rule again.

If the database can't be reached, the last rules stay in force. Until the service has read them for the first time after a start, it answers nothing (503): there could be a rule.

## API

These routes need the service key or a signed-in person with the role. Application keys never reach them.

| Route | Role | |
|---|---|---|
| `GET /model-rules` | admin, operator, auditor | All rules with their `version`, who changed them last, the workspaces without a rule of their own, and the models that are served now |
| `PUT /model-rules/{scope}` | admin | Set the rule of `organisation` or of a workspace (its ID). Every setting is needed. Answers like `GET /model-rules` |
| `DELETE /model-rules/{scope}` | admin | Take a rule away: the workspace follows the organisation's again. Answers like `GET /model-rules` |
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

A service that works for a person, such as the admin console, [names them](identity.md#roles-on-the-administration-routes) in `X-NETTRADES-On-Behalf-Of`, so the list of changes shows who decided.

A request that the rule refuses gets 403 with the code `model_not_allowed`, in the OpenAI shape. `GET /v1/models` lists only what the caller's workspace may use.

## What follows the rules

| | |
|---|---|
| The [inference API](inference-api.md) | yes, by the key's workspace |
| The supervisor graph: classifying a request, the medical screening question, general answers | yes, by the thread's workspace |
| The older agents (`make_llm_for_track` in `src/core/tools/inference.py`) | not yet: they call their engine directly |
| The web chat | yes, the organisation's rule: it asks through the inference API (#449). A workspace's own rule follows with the sign-in per workspace (#272) |
| Chat on a NODE itself | not yet: the person at the computer chooses |

## Code

| File in `src/core/` | |
|---|---|
| `model_rules.py` | The rules and the decision (migration 0018) |
| `placement.py` | Applies them to every request it places, and asks the NODEs which models they have |
| `routes/model_rules.py` | The administrator's routes |

The panel is `launcher/model-rule.js`. The image of the web pages holds a copy. Both sides pass on only the requests on a short list, with the service key: the Launcher's main process (`launcher/coordinator-api.js`) and the admin console's app (`app/admin.py` in `deploy/docker/nettrades-ui`).
