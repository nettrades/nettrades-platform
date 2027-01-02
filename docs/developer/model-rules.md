# Which model answers

The administrator decides which model answers in the organisation, in the Coordinator's admin console or in the Launcher. Until then, people and applications choose any model that is served.

An organisation that needs consistent answers can answer everything with one model, for example the one trained on its own data. It can also offer a short list, or leave the choice to the [AI Router](ai-router.md).

There is one rule for the organisation. A workspace can have its own, which then counts in place of the organisation's. Application keys belong to a workspace, so they follow its rule.

A model that [learned from the answers of a workspace's experts](good-answer-fine-tuning-loop.md#examples-from-the-answers-of-experts) answers only the people of that workspace. No rule changes that.

## Who chooses the model

Three things decide, one after the other. Each can only narrow what the one before it allows:

1. **The operational mode** says where a request may go: only to the organisation's own computing (100% Sovereign AI), also to the GPU marketplace (Hybrid Mode), or also to external AI providers (Cloud).
2. **The administrator's rule** says which models may answer.
3. **A person, an application or the AI Router** chooses among the models that are left and loaded.

What there is to choose from depends on how the models run:

| Set-up | Who chooses | Why |
|---|---|---|
| A NODE on its own, without a Coordinator | The person at the computer | The model runs on this computer, for this person |
| Computers with models of their own, and a Coordinator | The person, for the chat on their computer. For everything that goes through the Coordinator, the rule counts | Each computer can load another model without disturbing the others |
| Computers joined in an [RPC cluster](rpc-clusters.md) (llama.cpp splits one model across them) | The administrator, for everyone. Or `auto`, among the models that are loaded | The cluster has one model. For another one, every computer has to load its part again, and nobody gets an answer meanwhile |
| vLLM or SGLang in the data centre | People, within the rule, when there are several engines | Each engine has one model. Several engines give a choice |
| NVIDIA Dynamo in the data centre | People, within the rule | Its workers can have different models behind one address. Dynamo then chooses the worker, not the model |
| GPU marketplace, external AI providers | Not built yet | Only in Hybrid Mode and Cloud, and within the rule |

These set-ups can be combined. For example, a cluster holds the large model for everyone, a vLLM engine in the data centre a fast one, and `auto` chooses between the two.

**The administrator's three choices** for the organisation, or for one workspace:

- **One model for everything** (`fixed`): for consistent answers, or because company policy says so. It counts whatever a person, an application or the router would choose.
- **The AI Router chooses** (`auto`): by measured speed, load and the limits below, with failover to the next model of the administrator's list.
- **People choose** (`any` or `listed`): among all models, or among the ones on a list.

### What each kind of engine can do

`GET /inference/engines` says the same for the engines of your installation (`kinds`, from `src/core/engine_kinds.py`).

| Engine | Models at a time | To get another model | Good to know |
|---|---|---|---|
| llama.cpp on one computer | One | It starts again: seconds | The model has to fit into one computer. A few answers at once |
| llama.cpp RPC cluster | One | The administrator changes it; every computer loads its part: 6 to 30 seconds [in our tests](rpc-clusters.md#measured), longer for larger models | Makes a larger model possible, not a faster answer. 4 answers at once. When a computer leaves, all answers that are being written are lost |
| vLLM, SGLang | One for each server, with adapted versions (LoRA) of it | Start another server next to it | Made for many requests at once |
| NVIDIA Dynamo | Several: one for each worker | Add workers; the others go on | Made for many requests at once |

Nothing here loads another model because a request asks for it. llama.cpp could do that (its router mode), but in a cluster one person's wish would then stop everybody's answers.

Sources: llama.cpp on [several GPUs](https://github.com/ggml-org/llama.cpp/blob/master/docs/multi-gpu.md) and [RPC](https://github.com/ggml-org/llama.cpp/blob/master/tools/rpc/README.md), vLLM on [several models](https://docs.vllm.ai/en/latest/usage/faq/) and [splitting one](https://docs.vllm.ai/en/stable/serving/parallelism_scaling/), SGLang on [several servers](https://github.com/sgl-project/sglang/blob/main/docs/docs/advanced_features/dp_dpa_router_guide.mdx), Dynamo on [several models](https://github.com/ai-dynamo/dynamo/blob/main/docs/fern/pages/developer-guide/knowledge-base/modular-components/frontend/serve-several-models.mdx) and [choosing a worker](https://docs.nvidia.com/dynamo/latest/knowledge-base/modular-components/router/overview).

### When a request names no model

The first of these that is set answers:

1. the rule's `default_model`;
2. `NETTRADES_DEFAULT_MODEL`, a [setting of the installation](environment-variables.md);
3. the model of the RPC cluster, while one is started: the administrator has started it for the organisation;
4. the model that the NODEs have loaded.

`GET /model-rules` shows what that is now (`installation_default`) and where it comes from (`installation_default_from`: `setting`, `cluster` or `nodes`).

## Deciding it on the screen

The panel **Which model answers in your organisation?** is in the admin console under **AI models**, and in the Launcher under **Settings** on a computer that administers a Coordinator. It is the same panel in both.

It begins with **What runs here now**: every engine with its models, and of one that can't answer, why not. An RPC cluster is marked "one model for everyone". **What each engine can do** folds out [what each kind can do](#what-each-kind-of-engine-can-do) and what another model costs there. In every list, the engine stands next to the model.

Below are four cards for who chooses:

| Card | The rule's `choice` |
|---|---|
| 🎯 Always the same model | `fixed` |
| 📋 People choose from your list | `listed` |
| ⚡ The AI Router chooses | `auto` |
| 👥 People choose freely | `any` |

1. Pick a card. Below it are only the settings that belong to it. **What this means** says in sentences what the rule would do, and what happens while the engine of the model is away.
2. **Try it** shows what would happen to a sample request, for example one that names another model.
3. Press **Save**. Nothing changes before that. The rule applies from the next message.

- **For** chooses between everyone and one workspace. It appears once there is a second workspace.
- **The AI Router's list** (the models of `auto`, best first) is edited in the same place.
- **Less variation in the answers** sets the temperature and the seed for every request.
- **Earlier rules** lists who set which rule and when. **Use again** fills an earlier one in; Save puts it back in force.
- The panel asks before it saves a model that nothing serves now, for example a slip of the pen or a new version that doesn't run yet.
- When somebody else changed a rule in the meantime, nothing is overwritten: the panel shows the rule in force and keeps what was filled in.

## What people see

In the web chat, the menu at the top has only the models that the rule allows. The one marked **(default)** answers when a person chooses none: the rule's `default_model`, or else the [installation's default](#when-a-request-names-no-model). The line under each answer names the model that wrote it. When a rule changes while a page is open, it applies from the next message, and the page reads the new list.

While an RPC cluster is away, a question to its model gets a sentence that says so, with a button to ask again. The conversation stays as it is.

## What a rule says

| Setting | Values | |
|---|---|---|
| `choice` | `any` | People and applications choose any model that is served. This is the start |
| | `listed` | They choose from the models of the rule |
| | `fixed` | The one model of the rule answers everything |
| | `auto` | The AI Router chooses for every request, from the administrator's list for [`auto`](ai-router.md#the-model-auto) |
| `models` | names | The models of a `listed` or `fixed` rule |
| `default_model` | a name, `auto` or `null` | The model of a request that names none. `null` means the [installation's default](#when-a-request-names-no-model). Only `any` allows it |
| `other_models` | `refuse` | A request for another model is refused. The message says what to ask for |
| | `use_default` | The default model answers it. The answer names the model that wrote it, and the request's record has both names |
| `temperature`, `seed` | a number or `null` | When set, every answer is written with it, whatever the request says |

Choose `use_default` for existing applications that have another model's name built in. Choose `refuse` when a wrong name should be noticed.

## Examples

| The organisation wants | Rule |
|---|---|
| Only its own model, on whatever engine has it | `fixed`, `models: ["acme-assistant@v3"]` |
| The same, with as little variation as possible | also `temperature: 0` and a `seed` |
| A choice between two approved models | `listed`, both names, one of them as `default_model` |
| The router's speed, but only with approved models | `listed`, their names, `default_model: "auto"` |
| The router's choice for everything, so that work goes on while a cluster is away | `auto`, with the cluster's model first on the [router's list](ai-router.md#the-model-auto) and a model of another engine after it |
| Another model for one department | a rule for that workspace |

## What a rule guarantees

- **A failure never changes the model.** When an engine fails, another engine with the same model is asked. When none is left, the answer is an error. Only where the rule leaves the choice to `auto` can another model of the list answer.
- **An RPC cluster that is away is said.** While its computers load the model or are missing, the request gets 503 with `Retry-After` and the code `cluster_recovering`, and the message names the model. No smaller model answers in its place.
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
- **A cluster with another model needs the rule changed too,** when the rule names the old one. Otherwise nothing has the rule's model, and requests get 503.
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
| The supervisor graph and all its agents, for every question to a model | yes, by the thread's workspace |
| The web chat | yes, the organisation's rule: it asks through the inference API (#449). A workspace's own rule follows with the sign-in per workspace (#272) |
| Chat on a NODE itself | the person at the computer chooses. A setting for organisations that want to limit that is next |

## Code

| File in `src/core/` | |
|---|---|
| `model_rules.py` | The rules and the decision (migration 0019) |
| `placement.py` | Applies them to every request it places, and asks the NODEs which models they have |
| `engine_kinds.py` | What each kind of engine can do with models, in words for the screens |
| `routes/model_rules.py` | The administrator's routes |

The panel is `launcher/model-rule.js`. The image of the web pages holds a copy. Both sides pass on only the requests on a short list: the Launcher's main process (`launcher/coordinator-api.js`) with the service key, and the admin console's app (`app/admin.py` in `deploy/docker/nettrades-ui`) as the person who is signed in.
