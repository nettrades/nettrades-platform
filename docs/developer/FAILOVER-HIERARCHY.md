# Failover hierarchy

What happens to a conversation when the RPC cluster it was using can't answer
(ADR-007). The rule behind it: **a conversation is never continued by another
model without permission.** The person sees either an answer from the model the
administrator chose, an answer from a fallback the administrator allowed, or a
clear "please try again".

Where it is in the code:

| Part | File |
|---|---|
| Which track answers, and the tiers | `src/core/supervisor.py` (`_select_inference_track`) |
| Whether the cluster can answer, and starting it again | `src/core/rpc_scheduler.py` (`pre_generation_check`, `keep`, `ready_within`) |
| Which computers are online | `src/core/node_health.py` |
| `503` with `Retry-After` | `src/core/routes/_shared.py` (`cluster_recovering`), the same on every route for conversations |
| The settings of a cluster | `src/core/cluster_store.py`, [RPC clusters](rpc-clusters.md#settings) |

This page is about conversations with the agents (`/invoke`, `/runs`,
`/threads/{id}/runs`). For applications that use the inference API, the
[AI Router](ai-router.md) tries another engine **with the same model**.

## Before each answer

A conversation that has used the cluster stays with it. The supervisor finds
that in the state that the thread's last turn has saved, so callers send the
same `thread_id` with every turn; without one there is no tie. A new
conversation goes to the cluster when it can answer, and starts on another
engine when it can't.

The tie ends when the administrator turns the cluster off, or starts another
one. The conversation then goes on with the engine that answers new ones, and
the event `unpinned` says so.

Before each answer the supervisor asks the scheduler whether the cluster can
answer now, for at most 5 seconds. It can when

- it is the cluster that the administrator has started,
- its engine has loaded the model, and
- every computer the engine uses is online.

The last one matters when a computer has lost its power: its heartbeats are
missing before the engine notices. In the first 45 seconds after a start of
the Coordinator it isn't checked, because the computers have to report again.

## The six tiers

| Tier | Setting of the cluster | What happens |
|---|---|---|
| **1. The cluster itself** | always | The scheduler starts it again at once with every computer that is online, also one that joined later and was waiting, when they can hold the model. This takes seconds to a few minutes, so the answer that is asked for now goes through the next tiers |
| **2. Dynamo** | `allow_dynamo_fallback` | The organisation's data-centre workers answer, when there are any |
| **3. The cluster with fewer computers** | `allow_rpc_partial_fallback` | The conversation waits up to 20 seconds for tier 1, and goes on with the same model |
| **4. Marketplace** | `allow_marketplace_fallback` | Rented capacity. The tier is chosen and recorded, but the marketplace isn't connected yet (#292) |
| **5. External API** | `allow_external_api_fallback` | An external provider. Chosen and recorded, not connected yet (ADR-045) |
| **6. Say so** | always, can't be turned off | `503` with `Retry-After: 30`. The conversation is saved |

Every setting is off until an administrator turns it on. **The operational mode
is the outer limit**: tier 4 needs Hybrid Mode or Cloud, tier 5 needs Cloud, and
in 100% Sovereign AI the hierarchy ends inside the organisation.

> **Direction (ADR-045).** The six tiers become the default placement policy,
> which an organisation can reorder; tier 6 stays last. Every pool becomes a
> registered provider, "the same model" means the same family and version,
> weights checksum and quantisation, and a conversation can move to another
> provider with the same model between two answers.

## When the cluster starts again

While a cluster is started, the scheduler looks at it every second, and at once
when the health monitor reports a computer offline.

| What happened | What it does |
|---|---|
| A computer that the engine uses is offline, or was taken out of the cluster | Starts again with the ones that are left |
| A computer announces that it stops | Lets answers that are being written end, for at most 20 seconds, then the same |
| The ones that are left can't hold the model | Turns the engine off and waits. The reason, with the computers that are missing, is in `engine.why` |
| The engine ended | Tries again after 0, 10, 20, 40, 80, 160 and then every 300 seconds, without a worker that couldn't be reached |
| A computer comes back | Takes it in when the engine has had nothing to do for two minutes |

llama.cpp can't go on without a part of the model. So **every answer that was
being written is lost** when a computer leaves. The callers get the `503` of
tier 6, and the conversation keeps everything up to the last complete answer.

## Tier 6

`ClusterRecovering` is raised before an answer, when no tier helps, and during
one, when the cluster breaks. It goes straight to the caller. It doesn't count towards the
circuit breaker (`SupervisorCircuitBreaker`): a burst of requests to the
cluster would otherwise block Dynamo and local answers as well, for 30 seconds.

| What failed | Counts towards the circuit breaker |
|---|---|
| `ConnectionError`, `TimeoutError`, `asyncio.TimeoutError` | Yes; after 5 in a row it opens for 30 seconds |
| `ClusterRecovering` | No |
| Anything else | No; it is logged and raised again |

## What an administrator sees

The supervisor keeps its last 200 decisions in memory. The Routing tab shows
them, and `GET /routing/events` returns them:

| Event | Meaning |
|---|---|
| `selected` | A new conversation was given a track |
| `pinned` | A conversation stays with its track (once for each conversation) |
| `preflight_ok`, `preflight_fail` | The check before an answer from the cluster |
| `failover_tier2` to `failover_tier6` | Which tier decided |
| `unpinned` | The operational mode no longer allows the track, or the cluster was turned off |

## A computer that stops in the ordinary way

A GPU worker that is stopped (`systemctl stop nettrades-node`, a restart, a
shutdown) says so before it goes (`nettrades-netsvc/drain.go`):

1. It sends a last heartbeat with `"draining": true`. The Coordinator marks it
   offline and plans the cluster without it.
2. It keeps `rpc-server` running for 30 more seconds (`--drain-seconds`), so
   that answers that need it can end.
3. Then it stops. The service managers allow for it: systemd waits 90 seconds,
   and so does launchd. As a Windows service there is no time for step 2; the
   heartbeat is still sent.

Nothing can announce a power cut, a crash of the operating system or
`kill -9`. The engine notices a broken connection after about 15 seconds
(`net.ipv4.tcp_retries2` in `docker-compose.yaml`), and the Coordinator the
missing heartbeats after 30 to 40.

## Trying it out

`scripts/tests/failover/run-all.sh` goes through tiers 2, 3 and 6 with a real
cluster and asks you to stop and start its workers. One conversation goes
through all of it, and an answer only counts for the cluster when the cluster
has given it.

Without hardware, `src/core/tests/test_rpc_scheduler.py` and
`test_supervisor_policy.py` cover the decisions, `test_cluster_conversations.py`
runs whole conversations through the graph against two HTTP servers that play
the engines, and `test_cluster_engine.py` runs the scheduler's orders against
the program of the engine's container.
