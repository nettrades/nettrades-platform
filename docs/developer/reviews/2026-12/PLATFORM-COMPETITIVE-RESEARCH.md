# NETTRADES Competitive and Architecture Research

**Prepared:** 2026-12-08  
**Scope:** Research into installation, local model use, distributed inference,
security boundaries, scaling, and operations in adjacent products.  
**Method:** Reviewed primary product documentation and official project
repositories linked below. No products were installed or benchmarked for this
report. Vendor performance and scale statements are not independently
verified.

## Executive findings

1. **The easiest products start with one local model and one chat surface.**
   Jan, LM Studio, and Ollama make a local model usable without requiring a
   cluster or enterprise control plane. Jan documents a first-run model,
   hardware-fit information, and a local API; LM Studio offers GUI and
   headless operation; Ollama offers native installers and a simple model/API
   workflow.
2. **Do not conflate remote serving with distributed model execution.** LM
   Link makes a model on another device accessible through a local-looking
   endpoint. That is a useful remote-model UX pattern, but it is not evidence
   that a model is partitioned across machines. NETTRADES should make local,
   remote-single-node, and cross-node pipeline modes visibly distinct.
3. **Production distributed serving is built around explicit trust and
   topology boundaries.** NVIDIA Dynamo places an authenticated gateway in
   front of its API and keeps discovery, workers, and internal communication
   planes inside a trusted network. vLLM documents multi-node tensor and
   pipeline parallelism with Ray and consistent worker environments. Neither
   is a plug-and-play solution for arbitrary desktop hardware mixes.
4. **The current llama.cpp RPC backend is a release-blocking security
   question for sensitive workloads.** Its official RPC README calls the
   feature a fragile, insecure proof of concept and says never to run it on an
   open network or in a sensitive environment. The upstream security policy
   says not to use RPC when the model cannot run in a secure, isolated
   environment or must be exposed to an untrusted network. A WireGuard or TLS
   tunnel may reduce network exposure, but does not by itself establish that
   the RPC protocol/runtime is safe for commercial sensitive data. Keep it
   experimental until a security review approves the actual architecture; if
   it cannot meet the required bar, select a different execution path.
5. **Public volunteer compute is a different trust model from enterprise
   compute.** Petals explicitly warns that peers in a public swarm may recover
   inputs/outputs or alter results, and recommends private swarms of trusted
   participants for sensitive data. NETTRADES must not imply that joining an
   unknown public worker is equivalent to joining an organization-controlled
   Coordinator.
6. **A desktop product and an enterprise serving platform have different
   installation paths.** Native desktop installers lower Node adoption
   friction. Datacenter products such as Dynamo target containers,
   Kubernetes, and operator-managed infrastructure. Open WebUI documents a
   low-friction single instance and a distinct shared-services architecture
   for horizontal scaling. NETTRADES should preserve a simple Node-only path
   and offer a separate, progressively more operational Coordinator path.

## Product comparison

| Product | Primary role and installation pattern | Distribution / model behavior | Security and operations lessons |
| --- | --- | --- | --- |
| **LM Studio** | Desktop GUI plus a headless `llmster` service; model downloads and load/unload APIs are available. | Local model serving; LM Link can expose a remote device's model as an endpoint. This is not a documented cross-node layer-splitting system. | Localhost is the default server host. Network binding and API-token authentication are explicit settings; do not copy optional authentication for a multi-user Coordinator. |
| **Ollama** | Native macOS, Windows, and Linux onboarding with local model pull/run and API access. | Local model runtime and API; not a heterogeneous node-cluster scheduler. | The local API is unauthenticated by default. Keep local-only unless protected by a deliberate authenticated network boundary. |
| **Jan** | Cross-platform desktop app, default model downloaded on first launch, model browsing, local chat. | Local model selection, with separate cloud/custom endpoint support; built-in local OpenAI-compatible API. | API binds to `127.0.0.1` by default; API-key authentication and trusted hosts are configurable. The docs warn that remote providers are not offline/local. |
| **exo** | Consumer-oriented peer discovery, dashboard, and distributed inference across connected devices. | Topology-aware placement and multi-device execution, with platform/hardware support narrower than NETTRADES' target. | The project documents version/build compatibility constraints across devices. Do not extrapolate its Apple-oriented ease of use to all Windows/Linux and mixed-vendor pairings. |
| **llama.cpp RPC** | A low-level backend exposing remote CPU/accelerator devices to a llama.cpp client. | Supports heterogeneous device backends in its examples and distributes model weights/KV cache across devices. | Official docs explicitly mark RPC fragile/insecure and prohibit open-network or sensitive-environment use. This is not presently a production security endorsement. |
| **vLLM** | High-performance serving runtime, commonly deployed as a controlled GPU service. | Documents single-node tensor parallelism and multi-node tensor-plus-pipeline parallelism using Ray; multi-node recipes require consistent environments and model availability. | Ray control traffic is not encrypted by default; keep it on a trusted network. This is not a general desktop mesh installer or evidence of arbitrary mixed-vendor compatibility. |
| **NVIDIA Dynamo** | Datacenter inference orchestration, with a local container quickstart and Kubernetes/operator production path. | Separates API frontend, routing, discovery, and inference workers; supports request routing and configurable request migration. Current local quickstart documents NVIDIA GPU and Intel XPU paths. | Production guidance requires an authenticating gateway for external traffic and isolation of internal planes. Graceful shutdown is automatic; request migration is off by default and must be configured and observed, not assumed. |
| **Petals** | Decentralized public swarm or operator-run private swarm; setup is developer-oriented rather than a consumer desktop installer. | Distributes model layers across peers; useful as a reference for volunteer compute and unreliable peers. | Public peers may observe/alter data or results. The project's own guidance says not to use public swarms for sensitive data and recommends trusted private swarms. |
| **Open WebUI** | Self-hosted chat/control UI; simple single instance, with container, VM, managed-container, and Kubernetes deployment paths. | Inference is independent and connects to separate model servers/providers. | For multiple replicas, use shared database, Redis, vector service, and file storage. Enterprise guidance documents SSO/RBAC/model permissions and audit. Database migrations must be controlled; do not run old and new application versions concurrently against a schema-incompatible database. |

## Detailed observations and NETTRADES implications

### 1. Node installation and first-use experience

- **Jan's first-run path is a useful benchmark for simplicity:** install the
  app, launch it, wait for a default model download, and chat. Its model Hub
  reports whether a model fits the user's hardware. NETTRADES should make
  hardware fit, model size, download progress, and the first successful local
  response part of a single guided path.
- **LM Studio separates GUI use from headless service use.** Its local model
  management APIs (download status, model listing, load/unload) are useful
  patterns for a Launcher backed by a supervised native runtime. Keep runtime
  management behind a typed local service rather than making UI code own
  privileged process control.
- **Ollama demonstrates a concise install-and-run API contract**, but its
  local unauthenticated API is an unsafe default for a network-exposed
  multi-user service. NETTRADES should bind local-only by default and make
  remote access require authenticated, authorized configuration.
- Keep first launch independent of a Coordinator, Docker, WSL, Odoo, or a
  Hub account. Make Coordinator enrollment an optional later step. The
  Coordinator installer should be a separate guided server deployment, not
  bundled into the mass-market Node footprint.

### 2. Model choice, routing, and distributed execution

- Provide one user-facing model selector, but make its scope explicit:
  **This device** selects a Node-local model; **Organization** selects a
  Coordinator model profile. Show the selected model identity and whether
  the request is local, routed to one remote Node, or distributed across a
  tested pipeline.
- LM Link is a good precedent for the "model runs elsewhere but is easy to
  use here" experience. Do not describe that pattern as distributed
  inference. It can be a lower-complexity milestone before model-parallel
  cross-node execution.
- Treat cross-node partitioning as a backend-specific capability, not a
  property implied by heterogeneous hardware. Publish a tested matrix by
  model, runtime version, OS, accelerator backend, link type, and supported
  topology. vLLM's multi-node recipe has environment assumptions; exo's
  platform constraints are narrower; llama.cpp's heterogeneous RPC example
  does not establish production support or security.
- Keep model identity and artifact digest pinned through admission,
  scheduling, retries, and failover. A worker should advertise capabilities
  and health; the Coordinator should select only a compatible, policy-approved
  topology. Do not silently substitute a smaller model or an external provider.

### 3. Security and trust

- **llama.cpp RPC must not be approved for sensitive production use merely
  because it is placed behind a VPN or encrypted tunnel.** The upstream
  project describes the backend itself as fragile and insecure. Transport
  encryption protects data in transit; it does not prove that the server's
  protocol/parser/execution behavior is safe against a malicious or
  compromised peer. Require a dedicated threat model, independent review,
  constrained runtime isolation, protocol/security testing, identity and
  network restrictions, and an explicit security approval. If that cannot
  satisfy the product's threat model, use a different backend for production
  distributed inference.
- Split external client traffic from internal control and worker traffic.
  Dynamo's documentation is explicit: the frontend is reached through an
  authenticating gateway; internal discovery, events, and worker services
  must not be reachable by untrusted clients. NETTRADES should apply the same
  boundary to Coordinator APIs, Node enrollment, worker control, and
  inference transports.
- Jan and LM Studio expose useful desktop defaults (loopback bind and
  configurable tokens), while Ollama's local API has no auth by default.
  NETTRADES should use the more conservative default for any listener that
  might be reachable beyond the local user/session.
- Petals is a strong reminder that distributed compute changes the data
  trust model: a remote layer host can observe activations and can affect
  output correctness. Node enrollment must identify the organization and
  trust domain; public or unknown peers must never be treated as eligible for
  private enterprise prompts.
- Treat model files and runtime binaries as supply-chain inputs. Verify
  artifact digests, record source and license, sign installers/updates, and
  keep provenance. Upstream llama.cpp security guidance specifically
  recommends verifying downloaded artifact hashes.

### 4. Reliability and operational maturity

- Dynamo documents graceful worker draining, request migration limits, and
  migration metrics; migration is disabled by default and must be enabled
  deliberately. NETTRADES should likewise distinguish:
  - graceful shutdown for admitted requests;
  - retrying a request that has not started;
  - replaying or migrating an in-progress generation;
  - terminal failure when no safe compatible worker remains.
- Exact continuation across a worker loss is a strong claim. Only promise it
  where the backend captures sufficient request/KV/token state and integration
  tests prove that output is neither lost nor duplicated. Otherwise return an
  explicit interruption and make retry behavior policy-driven.
- Open WebUI's scaling guide makes the single-node-to-cluster boundary
  concrete: local SQLite/local storage are convenient for one instance;
  multiple replicas require shared database, coordination, vector storage,
  and file storage. NETTRADES must similarly define a supported single-VM
  Coordinator profile and a distinct horizontally scaled profile with durable
  state, backups, migrations, and load evidence.
- Open WebUI explicitly warns to control schema migrations and avoid old and
  new versions serving concurrently when a release changes the schema.
  NETTRADES should specify upgrade compatibility across Coordinator database
  schema, Node protocol, runtime, RPC/backend versions, and model artifact
  format. Use canaries or maintenance gates only where mixed-version operation
  is proven safe; provide backups and a tested rollback/recovery path.
- Dynamo's local container quickstart is for trying the stack; its docs
  distinguish the Kubernetes production path and warn against exposing
  internal services. NETTRADES should label development Compose separately
  from production deployment and provide safe, supported defaults for each.

### 5. UI and inference engine separation

- Open WebUI demonstrates that a chat interface and inference runtime can be
  independent components. The NETTRADES Launcher should own a clean user
  experience and local runtime lifecycle, while Coordinator APIs own team
  identity, policy, model catalog, placement, usage, and audit.
- Preserve an OpenAI-compatible inference API for interoperability, but do
  not treat API compatibility as authentication, tenant isolation, quota
  enforcement, or audit. Apply identity and policy at the Coordinator
  boundary, and keep internal worker/control APIs private.
- Keep Odoo and `odoo-proxy` outside Node and Coordinator Core. Optional
  business connectors should be independently enabled and must not be on the
  inference request path unless the user explicitly invokes a governed
  connector workflow.

## Recommended sequence for NETTRADES

1. **Security decision gate:** mark current llama.cpp RPC integration
   experimental and unsuitable for sensitive production use until reviewed
   against upstream's published warning. Do not let a VPN-only change close
   this gate. Select a production-compatible backend or establish and test a
   security case before enabling distributed RPC in commercial deployments.
2. **Ship a dependable standalone Node:** native signed installers, guided
   hardware/model fit, model download and integrity verification, local chat,
   resource admission, safe updates, and loopback-only local API.
3. **Ship a separate Coordinator:** Odoo-independent installation, scoped
   enrollment, identity/RBAC, durable model/node state, audit, policy-based
   routing, and a clear governed-chat path in Launcher.
4. **Prove one remote model-serving path:** a Coordinator-routed request to
   one trusted Node hosting a compatible model. Establish API, identity,
   policy, error, and telemetry contracts before enabling a multi-node split.
5. **Enable distributed topologies incrementally:** only publish
   model/backend/hardware combinations with reproducible integration and
   hardware rehearsals. Include worker loss, drain, timeout, model mismatch,
   network loss, and safe recovery tests.
6. **Scale and enterprise hardening:** define workload/SLOs, shared-state
   architecture, backups/RPO/RTO, signed release pipeline, staged upgrades,
   telemetry, support policy, and connector governance. Do not infer scale
   from competitor marketing or a single concurrency test.
7. **Make claims testable:** give each issue acceptance criterion a stable ID,
   link it to a regression test and required CI job, and keep hardware,
   performance, and release-install evidence separate from ordinary unit
   tests. The NETTRADES-specific test matrix and traceability proposal are in
   the [implementation plan](PLATFORM-AGENT-IMPLEMENTATION-PLAN.md).

These comparisons inform product choices; they are not evidence that NETTRADES
already meets the same installation, security, or scale properties. The
current code findings and release gates are recorded in the
[completion report](NODE-COORDINATOR-COMPLETION-REPORT.md).

## Source notes

Sources were reviewed on 2026-12-08. Documentation and supported features
change; re-check the relevant current version before making implementation or
compatibility commitments.

### Desktop and local model products

- [LM Studio server](https://lmstudio.ai/docs/developer/core/server)
- [LM Studio headless service](https://lmstudio.ai/docs/developer/core/headless)
- [LM Studio LM Link](https://lmstudio.ai/docs/developer/core/lmlink)
- [LM Studio authentication](https://lmstudio.ai/docs/developer/core/authentication)
- [LM Studio network serving](https://lmstudio.ai/docs/developer/core/server/serve-on-network)
- [LM Studio model download API](https://lmstudio.ai/docs/developer/rest/download)
- [LM Studio model load API](https://lmstudio.ai/docs/developer/rest/load)
- [Ollama quickstart](https://docs.ollama.com/quickstart)
- [Ollama API authentication](https://docs.ollama.com/api/authentication)
- [Jan desktop quickstart](https://docs.jan.ai/desktop/quickstart)
- [Jan local API server](https://docs.jan.ai/desktop/api-server)

### Distributed inference and runtime security

- [exo project](https://github.com/exo-explore/exo)
- [llama.cpp RPC backend README](https://github.com/ggml-org/llama.cpp/tree/master/tools/rpc)
- [llama.cpp security policy](https://github.com/ggml-org/llama.cpp/blob/master/SECURITY.md)
- [vLLM parallelism and scaling](https://docs.vllm.ai/en/latest/serving/parallelism_scaling.html)
- [NVIDIA Dynamo local quickstart](https://docs.nvidia.com/dynamo/latest/cli/getting-started/quickstart)
- [NVIDIA Dynamo frontend](https://docs.nvidia.com/dynamo/latest/knowledge-base/modular-components/frontend/overview)
- [NVIDIA Dynamo secure deployment guidelines](https://docs.nvidia.com/dynamo/latest/security/secure-deployment-guidelines)
- [NVIDIA Dynamo request migration](https://docs.nvidia.com/dynamo/latest/kubernetes/fault-tolerance/request-migration)
- [NVIDIA Dynamo graceful shutdown](https://docs.nvidia.com/dynamo/latest/kubernetes/fault-tolerance/graceful-shutdown)

### Decentralized compute and self-hosted UI

- [Petals project](https://github.com/bigscience-workshop/petals)
- [Petals security, privacy, and AI safety](https://github.com/bigscience-workshop/petals/wiki/Security,-privacy,-and-AI-safety)
- [Petals private swarm guide](https://github.com/bigscience-workshop/petals/wiki/Launch-your-own-swarm)
- [Open WebUI deployment guide](https://docs.openwebui.com/deployment)
- [Open WebUI scaling guide](https://docs.openwebui.com/getting-started/advanced-topics/scaling)
- [Open WebUI enterprise architecture](https://docs.openwebui.com/enterprise/architecture)
- [Open WebUI enterprise security](https://docs.openwebui.com/enterprise/security)
