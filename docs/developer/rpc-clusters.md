# RPC clusters

An RPC cluster splits one model across the GPUs of several computers
(ADR-024). Each computer is a **GPU worker**: a NODE that runs `rpc-server`
([Installing a GPU worker](gpu-worker.md)). The Coordinator's scheduler
(`src/core/rpc_scheduler.py`) divides the model's layers between the
workers in proportion to their GPU memory, starts the master, and rebuilds
the split when a worker fails.

Clusters are the Coordinator's own records, in `nettrades_infra`
(`src/core/cluster_store.py`, migration `0012_rpc_clusters.sql`). They don't
depend on Odoo.

## Creating a cluster

1. Install the GPU workers and let them enrol. Each one appears in
   `GET /nodes` with the role `rpc_worker`.
2. Create the cluster:

    ```bash
    curl -sS -X POST https://coordinator.example/api/rpc-clusters \
      -H "Authorization: Bearer $LANGGRAPH_API_KEY" -H 'Content-Type: application/json' \
      -d '{"name": "office", "allow_dynamo_fallback": true}'
    ```

3. Name its workers by their node keys:

    ```bash
    curl -sS -X PUT https://coordinator.example/api/rpc-clusters/1/members \
      -H "Authorization: Bearer $LANGGRAPH_API_KEY" -H 'Content-Type: application/json' \
      -d '{"node_keys": ["nd_01J...", "nd_01K..."]}'
    ```

4. Start it: `POST /rpc/relaunch` with `{"cluster_id": 1}`, or **Relaunch**
   in the Launcher's Cluster tab.

## Routes

| Route | What it does | Role (signed in) |
|---|---|---|
| `GET /rpc-clusters` | Every cluster, its settings and its workers | admin, operator or auditor |
| `GET /rpc-clusters/{id}` | One cluster | admin, operator or auditor |
| `POST /rpc-clusters` | Create a cluster. `201`; `409` if the name is taken | admin |
| `PATCH /rpc-clusters/{id}` | Change its name or settings | admin |
| `PUT /rpc-clusters/{id}/members` | Make the listed nodes its workers; its other workers leave | admin |
| `DELETE /rpc-clusters/{id}` | Remove the cluster. Its workers stay enrolled, in no cluster | admin |
| `GET /cluster/{id}` | The cluster with the health monitor's live node state (the Launcher's Cluster tab) | service key only |
| `POST /rpc/relaunch` | Start the cluster, or restart it without a failed worker (`exclude_node_id`, a node key) | service key only |

The service key is accepted on every route. Each change is recorded in
`nettrades_rpc_cluster_change` with who made it.

- A worker must be an active NODE with the role `rpc_worker`, and belongs to
  at most one cluster. `PUT .../members` changes nothing if any listed node
  doesn't qualify: `404` for an unknown node, `422` for a node that isn't an
  active GPU worker, `409` for a node in another cluster.
- An unknown field is refused (`422`), so a misspelt setting is an error.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `name` | required | 1 to 100 characters, unique (case ignored) |
| `allow_dynamo_fallback` | `false` | When the cluster can't serve, use the organisation's Dynamo workers |
| `allow_rpc_partial_fallback` | `false` | Use the workers that are still up |
| `allow_marketplace_fallback` | `false` | Use HUB marketplace capacity |
| `allow_external_api_fallback` | `false` | Use an external AI API; needs `external_api_provider` and `external_api_model` |
| `external_api_provider`, `external_api_model` | empty | Letters, digits and `. _ : / -` only |
| `wireguard_mesh_subnet` | empty | The workers' WireGuard network, such as `10.100.0.0/24` |

The failover settings are tried in the order above, after the cluster's own
warm spares. **The operational mode is still the outer limit**: in 100%
Sovereign AI only Dynamo and the remaining workers are used, and in Hybrid
Mode no external API is used, whatever these settings say
(`src/core/operational_mode.py`, ADR-045). With none allowed, the request
fails with `503` and `Retry-After`, and the conversation is kept (ADR-007,
tier 6).
