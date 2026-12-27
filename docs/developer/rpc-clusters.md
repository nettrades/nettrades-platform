# RPC clusters

An RPC cluster runs one model that is too large for any single computer, by
splitting it across the graphics cards of several (ADR-024). Each computer is
a **GPU worker**: a NODE that runs `rpc-server`
([Installing a GPU worker](gpu-worker.md)). The Coordinator runs the engine,
llama.cpp's server, which needs no graphics card of its own, and keeps it
running when computers leave and come back.

An administrator creates the cluster, chooses its model, names its computers,
and starts and stops it. None of this needs access to Docker. Only a new model
has to be put into a folder of the Coordinator first.

## When to use one

llama.cpp splits a model by layers. The computers work one after the other on
each word, so a cluster makes a **larger model possible, not a faster
answer**. What follows from that:

| | A model on one computer | A model in a cluster |
|---|---|---|
| Models at the same time | As many as fit | **One**, for everyone who uses the cluster |
| Who chooses it ([all set-ups](model-rules.md#who-chooses-the-model)) | The person at that computer, or the administrator | The administrator |
| Changing it | The next question can go to another model | The engine starts again: seconds to minutes, and answers that are being written are lost |
| Speed of one answer | The computer's own | A little slower: every word crosses the network |
| Several answers at once | Share one card | 4 by default; more computers don't add places |
| When a computer leaves | Its own answers are lost | **All** answers of the cluster are lost; it starts again without that computer, if the others can hold the model |

So use a cluster for a model that fits nowhere else. When the model fits on one
card, several computers that each run it serve more people, and one that leaves
takes only its own answers with it.

### Measured

Qwen3.5 2B (Q4_K_M), three workers on the processor of one computer, 6 threads
each, connected at 1 Gbit/s, llama.cpp b13047. The numbers show the
proportions, not what your cards can do:

| | On one of them alone | Cluster of three |
|---|---|---|
| Ready after | 6.7 s | 15.8 s, with the weights sent over the network |
| One answer | 18.3 tokens/s | 14.0 tokens/s |
| Four answers at once, together | 38.7 tokens/s | 23.6 tokens/s |

A complete Coordinator with three GPU workers that share one RTX 5070 Ti, with
the same model:

| What happened | How long it took |
|---|---|
| The cluster was started, or given another model | Ready after 6 to 7 s; with Qwen3.5 9B (5.4 GB) after 27 s |
| A computer vanished while an answer was being written | The answer was lost. Ready again without that computer 7 s later |
| A computer vanished while nobody was using the cluster | Noticed by its missing heartbeats after 30 to 40 s, ready again 3 s later |
| A computer was stopped in the ordinary way | The answer was finished first. Then the cluster was away for 2 s |
| A computer came back | Taken in after two quiet minutes. The cluster was away for 3 s |
| The cluster was turned off | Less than a second |

A computer that loses its power doesn't close its connections. The engine then
notices it only after about 15 seconds, while it is writing an answer.

## Creating a cluster

1. Download a model on the page [Models on the server](models-on-the-server.md),
   or put its GGUF file into the Coordinator's models folder,
   `deploy/docker/dynamo-data/models`, for example with
   `scripts/download-model.sh`. A model in several files
   (`name-00001-of-00003.gguf` ...) goes there with all its parts.
   `GET /rpc-models` lists the files a cluster can run, with the graphics
   memory each one needs, and the files it can't run, with the reason.

2. Install the GPU workers and let them enrol. Each one appears in
   `GET /nodes` with the role `rpc_worker`.

3. Open **Cluster** in the admin console, or **Computers, Cluster** in the
   Launcher, and press **Make a cluster**: give it a name, tick its computers and
   choose its model. The page says whether the model fits into their graphics
   memory, and which files can't be used and why.

4. Press **Start**. The Coordinator refuses at once (`409`) when the computers
   couldn't hold the model even all together.

**Change** on the same page gives it another name, model or set of computers.
When it is running, the page says first that answers are lost, and it doesn't
send a model that wouldn't fit. When the organisation's
[rule](model-rules.md) keeps questions away from the cluster's model, the page
says so, and an administrator can change the rule there. **Remove** is there
once the cluster is stopped. An operator or auditor sees the page without the
buttons.

### With the API

1. Create the cluster and choose its model:

    ```bash
    curl -sS -X POST https://coordinator.example/api/rpc-clusters \
      -H "Authorization: Bearer $LANGGRAPH_API_KEY" -H 'Content-Type: application/json' \
      -d '{"name": "office", "model_file": "Qwen3.5-9B-Q4_K_M.gguf"}'
    ```

2. Name its computers by their node keys:

    ```bash
    curl -sS -X PUT https://coordinator.example/api/rpc-clusters/1/members \
      -H "Authorization: Bearer $LANGGRAPH_API_KEY" -H 'Content-Type: application/json' \
      -d '{"node_keys": ["nd_01J...", "nd_01K..."]}'
    ```

3. Start it: `POST /rpc-clusters/1/start`.

The answer to each request, and `GET /rpc-clusters`, say what the engine is
doing:

| `engine.state` | Meaning |
|---|---|
| `off` | The cluster isn't started |
| `waiting` | It is started, but the computers that are online can't hold the model. `engine.why` says how much is missing and who isn't there. It starts by itself as soon as there are enough |
| `starting` | The model is being loaded |
| `ready` | It answers. `engine.places` is the number of answers at once, `engine.context_tokens` the longest conversation |
| `failed` | It has ended; `engine.why` says why, and names the computers it couldn't reach or that are gone. It is tried again after 0, 10, 20, 40 ... 300 seconds |

One cluster runs at a time. Starting a second one is refused with `409` until
the first is stopped.

## Who gets answers from the cluster

A cluster is one of the engines of the [AI Router](ai-router.md), under the
model name you gave it. From the moment it is started, it answers

- **every request that names no model**, unless the administrator's
  [rule](model-rules.md) or `NETTRADES_DEFAULT_MODEL` names another one: you
  have started this model for the organisation;
- every request that names its model, as far as the rule allows it;
- requests for [`auto`](ai-router.md#the-model-auto), when its model is on the
  router's list.

This holds for the [inference API](inference-api.md) and for the agents alike.
To let it answer everything, whatever a request names, make its model the
`fixed` one of the rule. To keep work going while it is away, let the router
choose (`auto`) and put a model of another engine on the list after it.

## Choosing and changing the model

On the page (see above), or with the API:
`PATCH /rpc-clusters/{id}` with `{"model_file": "..."}` gives the cluster
another model. A cluster that is running loads it at once: answers that are
being written are lost, and the cluster doesn't answer until the new model is
loaded. When its computers can't hold the new model, the change is refused
(`409`) and the cluster goes on with the one it has.

`model` is the name the model answers to. It is the file's name unless you give
another one, such as `acme-assistant@v3` for a model trained on your
organisation's own data. A new file brings its own name, so that one name never
stands for two models by accident; to keep a name, send both fields.

The size and the number of layers are read from the file. A model that is made
for searching in documents (an embedding or reranking model) can't chat, so it is
refused with that reason. A model needs its
size plus 15 % for the conversations and the computing. How long a conversation
may be depends on what is left: the same 2B model allowed 224,512 tokens on
two workers with 4,000 MB each, and 4,096 tokens on two with 1,700 MB each.

## When computers leave and come back

| What happens | What the Coordinator does |
|---|---|
| A computer is stopped or restarted in the ordinary way | It announces that. Answers that are being written get up to 20 seconds; then the cluster starts again without it |
| A computer fails or loses its power | The cluster starts again without it, if the others can hold the model. Otherwise it waits, and says for whom |
| A computer comes back, or a new one is added | It joins when the cluster has had nothing to do for two minutes. **Start again** does it at once |
| The memory of a computer is used by something else | The model is split by what is free just before the start, and at most by what the worker offers |
| The engine can't reach a computer that sends heartbeats | It is left out for a minute, then tried again. One that was offline and is back is tried at once |
| The Coordinator restarts | The engine goes on. Nothing is changed for 45 seconds, until the computers have reported again |

While the cluster is away, no other model answers in its place without the
administrator's permission. An engine that has the same model takes over.
Without one, the agents follow the failover settings below. When these don't
help, and for applications, the request fails with `503` and `Retry-After`, and
the conversation is kept ([Failover hierarchy](FAILOVER-HIERARCHY.md), ADR-007).

Turning the cluster off is such a permission: requests that name no model go to
the engines that are left. A rule that names the cluster's model has to be
changed as well, or its requests get `503`.

## Routes

| Route | What it does | Role (signed in) |
|---|---|---|
| `GET /rpc-models` | The model files a cluster can run, and the ones it can't | admin, operator or auditor |
| `GET /rpc-clusters` | Every cluster with its settings, its computers and its engine as they are now | admin, operator or auditor |
| `GET /rpc-clusters/{id}` | One cluster | admin, operator or auditor |
| `POST /rpc-clusters` | Create a cluster. `201`; `409` if the name is taken | admin |
| `PATCH /rpc-clusters/{id}` | Change its model, name or settings | admin |
| `PUT /rpc-clusters/{id}/members` | Make the listed nodes its workers; its other workers leave | admin |
| `POST /rpc-clusters/{id}/start` | Start it, or start it again with every computer that is online now. `202` | admin |
| `POST /rpc-clusters/{id}/stop` | Turn it off | admin |
| `DELETE /rpc-clusters/{id}` | Remove the cluster. Its workers stay enrolled, in no cluster | admin |
| `GET /cluster/{id}` | The cluster with the health monitor's live node state | service key only |

The service key is accepted on every route. Each change, start and stop is
recorded in `nettrades_rpc_cluster_change` with who made it.

- A worker must be an active NODE with the role `rpc_worker`, and belongs to
  at most one cluster. `PUT .../members` changes nothing if any listed node
  doesn't qualify: `404` for an unknown node, `422` for a node that isn't an
  active GPU worker, `409` for a node in another cluster.
- An unknown field is refused (`422`), so a misspelt setting is an error.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `name` | required | 1 to 100 characters, unique (case ignored) |
| `model_file` | none | The model: a file below the models folder, as in `GET /rpc-models` |
| `model` | the file's name | The name it answers to: letters, digits and `. _ : / @ + -` |
| `allow_dynamo_fallback` | `false` | When the cluster can't serve, the organisation's Dynamo workers answer the questions that name no model, if the administrator's rule lets their model answer |
| `allow_rpc_partial_fallback` | `false` | A question waits up to 20 seconds for the cluster to start again with the computers that are left |
| `allow_marketplace_fallback` | `false` | Use HUB marketplace capacity |
| `allow_external_api_fallback` | `false` | Use an external AI API; needs `external_api_provider` and `external_api_model` |
| `external_api_provider`, `external_api_model` | empty | Letters, digits and `. _ : / -` only |
| `wireguard_mesh_subnet` | empty | The workers' WireGuard network, such as `10.100.0.0/24` |

The failover settings are tried in the order above. They decide what happens to
a question to the **agents** whose model only the cluster has, while it is away.
The cluster itself is always started again with the computers that are left,
when they can hold the model.
**The operational mode is still the outer limit**: in 100% Sovereign AI only
Dynamo and the remaining workers are used, and in Hybrid Mode no external API
is used, whatever these settings say (`src/core/operational_mode.py`, ADR-045).

## How it works

Clusters are the Coordinator's own records, in `nettrades_infra`
(`src/core/cluster_store.py`, migrations `0012_rpc_clusters.sql` and
`0018_rpc_cluster_model.sql`). The scheduler (`src/core/rpc_scheduler.py`)
compares them every second with the computers that are online and with the
engine, and gives the order that is due. The engine follows it in a container
of its own ([RPC fabric](rpc-fabric.md)), which can read the models and the
order and nothing else.
