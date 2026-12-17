# Selling spare capacity while in 100% Sovereign AI

Design proposal for [#201](https://github.com/nettrades/nettrades-platform/issues/201). **Status: proposed.** Nothing here is decided until the maintainer accepts it. Any ADR text it needs is prepared separately, because `DECISIONS.md` is human-only.

## Summary: what this proposes

1. **Sell requests first.** Buyers send API requests to catalogue models that the seller's computers run. No buyer code runs on the seller's computers. This works on every kind of hardware a NODE supports, and capacity can be given back in seconds.
2. **Use gVisor as the only sandbox.**
   - It runs the selling engine on Linux with NVIDIA GPUs, and later buyers' own containers.
   - A gVisor sandbox uses memory and CPU only while it runs, and the GPU stays with the host's driver. So the same hardware can move between the organisation's own work and sold work at any time.
   - A virtual machine with GPU passthrough takes the GPUs away from the host for as long as it exists (section 5).
3. **Offer containers second,** only on Linux computers with NVIDIA GPUs that are set aside while they are sold. Never on computers people use.
4. **No virtual machines,** except an optional confidential-computing offer for reserved listings later.
5. **The organisation's own work always comes first.**
   - Selling follows the administrator's schedule, or "whenever spare", and always keeps a reserve.
   - It gives capacity back when the organisation needs it.
   - On a NODE, the person at the computer comes first (ADR-046).
6. **Sold work is kept apart from the organisation:**
   - its own account, engine, model cache and network;
   - outbound connections to the HUB only;
   - none of the organisation's data, models or credentials within reach;
   - every GPU and computer is cleaned and checked before it returns to the organisation's own work.
7. **The mode doesn't change.** 🔴 100% Sovereign AI still means all of the organisation's own requests go to local GPUs, and external APIs are disabled. Selling brings other organisations' requests in, and none of the organisation's own requests go out (ADR-045 decision 8).

## 1. The use case

An organisation keeps its operational mode at 🔴 **100% Sovereign AI** because its own data must stay on its own network. It has spare capacity and wants other organisations to use it through the NETTRADES GPU marketplace.

- **Any of its hardware** can be sold:
  - data-centre servers (for example H100 or H200 with NVIDIA Dynamo);
  - GPU workstations;
  - NODEs on PCs;
  - CPU-only computers.
- **At any time the administrator chooses:** fixed windows (overnight, weekends, holidays), or whenever capacity is spare.

The rules this rests on, all proposed in the DECISIONS.md update:

- **ADR-045 decision 8:** the mode limits where the organisation's own requests go. Selling is a separate choice of the administrator, off by default, and possible in any mode.
- **ADR-037 notes d to f:**
  - reserved and interruptible listings;
  - a data-processing agreement with every listing;
  - sold capacity kept apart from the seller's own work, network and data;
  - verified locations (#203).
- **ADR-046:** NODE host safety. The person at the computer comes first.

## 2. What the code has today

| Area | What exists | Where | Use for selling |
|---|---|---|---|
| NODE engine | The daemon starts `llama-server` bound to 127.0.0.1, with its own API key file and no web UI, from the bundle's directory | `nettrades-netsvc/internal/engine/engine.go` | The selling engine is a second, separate instance of the same manager |
| Safety limits | Always on: a GPU memory reserve, short GPU batches when a display is driven, low priority, a memory cap | `nettrades-netsvc/internal/hostsafety/` | Applied to the selling engine too |
| Host-safety modes | Paused, Shared and Available, with quiet hours: designed, not built | `node-host-safety.md`, ADR-046, #173 to #175 | Selling only when Available, or on dedicated machines; Pause stops selling |
| GPU detection | NVIDIA, AMD, Apple and Intel | `nettrades-netsvc/internal/gpu/` | Decides which offers a computer can list |
| Model downloads | A SHA-256 is required | `nettrades-netsvc/internal/models/download.go` | Catalogue models with a model identity (ADR-045 decision 2) |
| WireGuard | Configuration limited to the Coordinator's network unless a full tunnel is chosen | `nettrades-netsvc/internal/wgconf/` (PR #198) | Sold work never uses the organisation's tunnel |
| Separate accounts | `rpc-server` runs under its own account | #163 | The pattern for the selling engine's account |
| Buying side | Failover tier 4 (`remote_marketplace`), the `nettrades_ai` provider, and the bridge to the HUB | `src/core/supervisor.py`, `src/core/tools/llm_factory.py`, `src/core/bridge_integration.py` | Unchanged: selling is a separate path |
| Operational mode | Stored on the Coordinator and applied to routing | PR #202 | Unchanged; the selling setting sits next to it |
| gVisor runtime | `RUNTIME_*` settings let a Compose service run under `runsc` | `deploy/docker/.env.example` | Its comment says gVisor can't use GPUs. That is out of date: gVisor's `nvproxy` supports NVIDIA GPUs (section 3) |
| Odoo prototypes (frozen) | A GPU sharing schedule (days, start and end, minimum free VRAM, automatic switch to public, payment mode); "internal" and "public" pools with a Docker or gVisor runtime; a field for confidential-computing capabilities | `odoo-modules/nettrades_gpu_admin/` | The ideas carry over to the Coordinator and the HUB. The code doesn't (ADR-037 decision 6) |

**Not built yet:**

- the HUB and its marketplace (roadmap M6);
- the provider registry (#180);
- application keys (#178, #179);
- the engine with reduced rights (#190);
- the firewall rule (#196);
- TLS pinning (#192);
- signed Linux updates (#193);
- data residency (#203).

## 3. What others do

| Who | What they do | What we take |
|---|---|---|
| Anthropic | Code Claude runs in claude.ai runs in an ephemeral gVisor container on isolated infrastructure. Cowork uses a full VM, because non-technical users can't judge commands. Each allowed outbound destination is treated as "a capability grant". | gVisor for untrusted code; outbound allow-lists kept minimal |
| Modal | Runs over 40 million gVisor containers a day, including GPU inference and multi-node training. NVIDIA GPUs go through `nvproxy`; it supports NVLink and NCCL, and InfiniBand through `rdmaproxy`. | gVisor with GPUs works at scale, multi-GPU included |
| Google GKE Sandbox | gVisor with NVIDIA GPUs: CUDA only. H100 and A100 are generally available; H200, B200 and RTX PRO 6000 are in preview. Google advises against GPU time-sharing between sandboxed pods. | Whole GPUs per sandbox; test H200 and B200 |
| gVisor | GPU support (`nvproxy`) is NVIDIA only and Linux only. It needs a driver version on gVisor's supported list. Compute and utility capabilities by default. No MIG. | Which hardware can run buyers' containers (section 6) |
| SaladCloud | Runs containers on consumer Windows PCs inside a Linux environment (WSL2) that it manages. Images are encrypted, workloads are monitored at runtime, and inbound connections are off. It states that some regulated data is out of scope. | Consumer PCs suit requests, not sensitive containers |
| Vast.ai, RunPod | Separate "community" hosts from "secure" data-centre tiers. RunPod says community hosts keep access to the containers they run. Both recommend the secure tier for sensitive data. | Trust classes matter to buyers (ADR-037) |
| NVIDIA confidential computing | H100 and H200 in confidential-computing mode, inside a confidential VM, attested through NVIDIA's attestation service. 8-GPU HGX boards use "protected PCIe" mode. Measured overhead is small, and smaller for large models. | An optional offer for reserved listings: it needs a VM and whole GPUs |
| NVIDIA GPU Operator with Kata | GPUs are bound to `vfio-pci`, and the host must not load the NVIDIA driver. All of a node's GPUs go to one VM. NVIDIA recommends allowing up to 20 minutes for a VM to start. | Why VMs don't suit "any time" selling (section 5) |
| OpenRouter (a request marketplace) | Buyers filter providers by data policy (no retention, no training), quantisation, price and region. | Buyers' filters in placement |
| vLLM | A per-request `cache_salt` stops one tenant's cached prompts being reused for another. | Per-buyer cache isolation |
| llama.cpp server | The prompt cache is kept per slot and reused by matching prefix. The slot-state endpoint can show prompts and can be turned off. | Per-buyer cache rules for `llama-server` |
| TOPLOC (ICML 2025), DiFR | Check that a provider serves the model and precision it claims. | Checking that sellers serve what they list (section 12) |
| Keylime | Remote attestation of TPM measured boot. | Checking servers before they return to own work |

## 4. The offers (point 1 of #201)

### 4.1 Requests (the default)

- **What buyers get:** the OpenAI and Anthropic API formats (ADR-044 decision 5) for catalogue models, through the HUB.
- **What runs on the seller's side:**
  - the NETTRADES engine from the signed release: `llama.cpp` on NODEs; vLLM, SGLang or NVIDIA Dynamo on servers;
  - catalogue weights, checked by SHA-256 (model identity, ADR-045 decision 2).

  Buyers choose the model, never the engine, the weights or the chat template.
- **Why it is the default:** it covers every kind of hardware, no buyer code runs, the engine and model are known, and it matches what most buyers want: an API key, not a machine.

Rules for the selling engine:

- **Its own instance:** its own OS account, model cache, port and key, separate from the organisation's own engine.
- **Where it runs:** inside a gVisor sandbox on Linux with NVIDIA GPUs. Elsewhere, under reduced rights (#190).
- **No reuse of cached prompts between buyers:**
  - vLLM: a `cache_salt` per buyer;
  - `llama-server`: prompt caching off between buyers, and the slot-state endpoint off.
- **No logging of request content.** Metering keeps counts only.
- **Fixed limits per request:** context length, output tokens and time.
- **The engine never runs tools or fetches anything.** Tool calls go back to the buyer as data, as on the NODE's own API.

### 4.2 Containers (second)

- **What buyers get:** they run their own container image (their own model, engine or batch job) on GPUs set aside for the lease.
- **Where:** only on Linux with NVIDIA GPUs whose driver is on gVisor's supported list, on computers or GPUs set aside while they are sold.
- **How it runs:**
  - `runsc` with `--nvproxy`, compute and utility capabilities only;
  - whole GPUs only, and never two buyers on one GPU at the same time;
  - images pulled through the HUB;
  - not run as root, with a read-only root filesystem;
  - a per-lease scratch volume, encrypted with a key that is discarded when the lease ends;
  - limits on CPU, memory, disk, number of GPUs and lease length;
  - **driver updates come first.** gVisor needs a driver version from its supported list. If an NVIDIA driver update the organisation needs isn't on that list yet, container selling pauses on that computer until a gVisor release supports it. The driver update is never held back for selling;
  - its own network namespace: no inbound connections, outbound only to the HUB relay and the HUB's model cache.
- **Later:**
  - several GPUs in one computer (NVLink): gVisor supports this;
  - several computers (InfiniBand): only if buyers need it.

### 4.3 Confidential (optional, later)

- For the `confidential-provider` class (ADR-037): a confidential VM with H100, H200 or Blackwell GPUs in confidential-computing mode, attested through NVIDIA's service.
- **The trade-off:** it is the only offer that protects buyers' data from the seller's own administrators. In the other offers, the data-processing agreement covers that (ADR-037).
- **The cost:** it needs a VM and whole GPUs, so it locks the computer for the lease. It suits only **reserved** listings on computers set aside for days or weeks, never "any time" switching.

## 5. Why gVisor and not virtual machines

The maintainer's experience with Kata Containers matches NVIDIA's documentation:

| | gVisor sandbox | VM with GPU passthrough (Kata) |
|---|---|---|
| The GPU | Stays with the host's NVIDIA driver, and is given to a sandbox while it runs | Bound to `vfio-pci`. The host's NVIDIA driver must not be loaded |
| Memory and CPU | Used as the workload needs them, and given back when it stops | Reserved for the VM for as long as it exists |
| Start | Seconds | Minutes (NVIDIA recommends allowing up to 20) |
| Unit | One container with whole GPUs | All of the node's GPUs, to one VM |
| Back to own work | Stop the sandbox, clean, check | Stop the VM, then give the GPUs back to the host driver |
| GPUs | NVIDIA only | Any PCIe GPU |

**So:** gVisor for selling at any time. A VM only for the optional confidential offer on reserved listings. Hardware gVisor can't sandbox sells requests only (section 6).

## 6. Each kind of hardware (point 4 of #201)

| Hardware | Requests | Containers | Confidential | Notes |
|---|---|---|---|---|
| Data-centre NVIDIA on Linux (H100, H200, B200; Dynamo, vLLM, SGLang) | Yes, engine in gVisor | Yes, on GPUs set aside | Optional, reserved only | The driver must be on gVisor's list. Test H200 and B200 with the pinned gVisor release |
| NVIDIA workstation and consumer GPUs on Linux | Yes, engine in gVisor | Only on dedicated computers | No | gVisor lists same-generation consumer cards as likely to work. Test each family |
| NVIDIA on Windows | Yes, reduced rights (#190) | No | No | gVisor doesn't run on Windows. WSL2 shares the Windows GPU driver, so it isn't used for buyers' code |
| AMD GPUs (Linux or Windows) | Yes, reduced rights | No | No | gVisor's GPU support is NVIDIA only |
| Apple silicon (macOS) | Yes, reduced rights | No | No | |
| Intel GPUs | Yes, reduced rights | No | No | |
| CPU-only computers | Small models and batch work | No | No | Little value; off by default |
| GPU workers in a split model (`rpc-server`) | Only as part of the seller's own engine | No | No | `rpc-server` accepts connections only from the Coordinator (#196), never from buyers |
| Computers people use (any of the above) | Yes, only when Available (ADR-046) | Never | No | Their files are on the same computer, and it can't be re-imaged |

## 7. When, how much, and giving capacity back (point 3)

For each pool (a NODE group, or a set of servers), the administrator chooses:

- **when:** fixed windows (for example 22:00 to 06:00, weekends, holidays), or **whenever spare**;
- **how much:** a reserve always kept for the organisation's own work, for example 2 GPUs or 20 %;
- **what:** which offers and which models;
- **the listing type:** interruptible (the default) or reserved (ADR-037).

**"Whenever spare"** means all of these hold:

- the organisation's own queue for that pool has been empty for a set time (for example 10 minutes);
- its GPUs are idle;
- for NODEs, the NODE is Available (ADR-046).

**Each GPU or computer moves through these states:** own work, selling, giving back, cleaning, checking, own work.

- **Giving back** happens when the organisation's demand returns or the window ends.
  - The pool stops taking new sold requests at once.
  - Requests in progress get a short deadline (for example 60 seconds). After that they fail loudly to the buyer, whose next request goes elsewhere (ADR-007).
  - Containers get a stop notice (for example 30 seconds), then they are stopped.
- **Reserved listings** are not given back early. The reserve covers the organisation's own work.
- **Pause** on a NODE stops selling at once (ADR-046).
- Because gVisor holds neither the GPU nor the memory, the whole cycle takes seconds to minutes. There is no reboot, and no GPU to rebind.

## 8. Keeping sold work apart (point 2)

- **A separate identity.** Sold work runs under its own OS account. It never runs as the daemon, the person using the computer, or the organisation's engine.
- **A separate engine and files.** It has its own engine instance, model cache and scratch space. It has no access to:
  - the organisation's model store;
  - the organisation's data and logs;
  - the NODE's configuration.
- **No credentials.** Coordinator, OpenBao, WireGuard and application keys are never readable inside. The sandbox holds only a per-lease credential for the HUB relay.
- **A separate network:**
  - no inbound ports;
  - outbound only to the HUB relay and the HUB's model cache;
  - the organisation's WireGuard network is never reachable.

  On Linux, sold work has its own network namespace, and on servers its own VLAN too. On Windows and macOS, where gVisor doesn't run, the operating system's firewall enforces this, with rules for the selling engine's account (to test, section 16).

  Before each selling period, the NODE daemon runs a test under the same limits as the sold work: connections to the organisation's addresses must fail. If the test fails, selling doesn't start.
- **Whole GPUs.** A GPU serves either the organisation or buyers, never both at once. On a computer with several GPUs, some can be sold while the others stay with the organisation.
- **End-to-end encryption** runs from the buyer's Coordinator to the sandbox. The HUB relays the traffic but can't read it (ADR-037).

## 9. Cleaning and checking before own work resumes (point 2)

After each container lease, and at the end of each selling period:

1. Stop the sandbox or the selling engine.
2. Clear GPU memory: reset the GPU where the GPU and driver support it. Otherwise, start a fresh engine process and rely on the driver's memory clearing, once that has been tested for that GPU family (section 16).
3. Discard the scratch volume's key, and delete the caches the sold work used.
4. Check that the NODE's binaries and configuration match the signed release (ADR-035, #193).
5. On servers, confirm the boot measurements with TPM measured boot (for example Keylime). Re-image on a schedule, or whenever a check fails.

Only then does the GPU or computer return to the organisation's own work. On computers people use, only requests are sold and no buyer code runs, so steps 1 to 4 apply.

## 10. Where the hardware is (point 6)

- Each listing records the country and site, and the seller's legal entity.
- NETTRADES verifies the location before the listing can take work that must stay in a jurisdiction (#203).

## 11. Metering, privacy and audit (point 5)

- **The seller sees** tokens in and out, GPU-seconds, lease time and earnings, never content.
- **The buyer sees:**
  - where the work was placed, and its jurisdiction (#203);
  - the model identity;
  - metering.
- **No content is logged** on the seller's side.
- **The seller's audit trail (ADR-038) records:**
  - selling turned on or off, and by whom;
  - the start and end of each selling period;
  - leases;
  - capacity given back;
  - cleaning and check results.

## 12. Checking that sellers serve what they list

- The HUB sends known prompts at temperature 0, at random times, and compares the results with the reference for that model identity.
- For large volumes, fingerprinting methods such as TOPLOC are to be evaluated.
- In the confidential offer, attestation covers the engine and the model's checksum.
- Reputation, measured throughput and uptime are recorded per provider (ADR-037 decision 4).

## 13. Administration (point 7)

On the Coordinator, a **"Sell spare capacity"** screen:

- **Off by default.** Turning it on needs the administrator and step-up sign-in (ADR-034), and is audited.
- **Per pool:**
  - offers and models;
  - the schedule;
  - the reserve;
  - the listing type;
  - the minimum price;
  - the location (#203).
- **The status of each pool:** own work, selling, giving back, cleaning or checking, with the last check result.
- **"Stop selling now".**
- It sits next to the operational mode, with the line: "Selling doesn't change where your own requests go."

In the **Launcher** on an enrolled NODE: "Selling spare capacity: on", greyed out, with "Set by your organisation". The person at the computer can still Pause.

**A NODE without a Coordinator:** selling is off for now. ADR-037 has a "verified individual" tier, which can come later.

## 14. Phases

| Phase | Scope | Needs |
|---|---|---|
| 1 | Requests on Linux servers with NVIDIA GPUs (engine in gVisor); schedules, reserve and giving back; the HUB relay, placement and metering | HUB (M6), #180, #178, #179, #192, #193, #196, #203 |
| 2 | Requests on NODEs: Windows, macOS and Linux, every GPU, under host safety | ADR-046 phases #173 to #175, #190 |
| 3 | Containers in gVisor on Linux computers with NVIDIA GPUs, set aside while sold; cleaning and measured-boot checks | Phase 1 |
| 4 (optional) | The confidential offer on H100, H200 and Blackwell, reserved listings only | Phase 3; ADR-037 `confidential-provider` |

## 15. Tests (from #201's acceptance criteria)

- With the mode at 100% Sovereign AI and selling on, none of the organisation's own requests reach the marketplace or an external API.
- From inside the sandbox, the organisation's network, Coordinator services, databases and secrets can't be reached.
- A GPU is cleaned before it returns to the organisation's own work. A computer returns only after its checks pass.
- Selling follows the schedule and keeps the reserve. The organisation's own demand takes capacity back within the notice time.
- Pause on a NODE stops selling at once.
- Selling is off by default. Turning it off stops new marketplace work at once.
- Requests from two buyers on one engine never reuse each other's cached prompts.
- A seller serving a different model from the one listed is detected by the known-prompt checks.

## 16. To decide or test

1. Requests first and containers second: does the maintainer agree?
2. Notice times: 60 seconds for requests, 30 seconds for containers?
3. Which GPU families clear memory on reset, and whether the driver clears memory between processes outside confidential-computing mode. Test per GPU family and driver.
4. H200 and B200 with the pinned gVisor release.
5. Individuals selling from a NODE without a Coordinator (ADR-037 "verified individual").
6. The licence question (ADR-016, ADR-037 note).
7. Correct the comment in `deploy/docker/.env.example` that says gVisor can't use GPUs.
8. On Windows and macOS: the selling engine's reduced rights with GPU access (#190), and limiting its network with the operating system's firewall.

## Sources

- Anthropic, How we contain Claude across products (25 May 2026): https://anthropic.com/engineering/how-we-contain-claude
- gVisor, GPU support: https://gvisor.dev/docs/user_guide/gpu
- gVisor, GPU workloads with Docker (2023): https://gvisor.dev/blog/2023/06/20/gpu-pytorch-stable-diffusion/
- Google, GKE Sandbox: https://docs.cloud.google.com/kubernetes-engine/docs/concepts/sandbox-pods
- Modal, joining gVisor's maintainers (November 2026): https://modal.com/blog/modal-gvisor-maintainer
- NVIDIA GPU Operator, deploy with Kata Containers: https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/26.3/deploy-kata-containers.html
- NVIDIA, Secure AI general availability (protected PCIe): https://developer.nvidia.com/blog/announcing-nvidia-secure-ai-general-availability
- Confidential computing on Hopper GPUs, a performance benchmark study: https://arxiv.org/abs/2409.03992
- SaladCloud architecture overview: https://docs.salad.com/products/sce/getting-started/architectual-overview
- RunPod security and compliance: https://docs.runpod.io/references/security-and-compliance
- Vast.ai security FAQ: https://docs.vast.ai/guides/reference/faq/security.md
- OpenRouter, provider selection: https://openrouter.ai/docs/guides/routing/provider-selection.md
- vLLM, prefix caching (`cache_salt`): https://docs.vllm.ai/design/v1/prefix_caching.html
- llama.cpp, KV cache reuse with `llama-server`: https://github.com/ggml-org/llama.cpp/discussions/13606
- TOPLOC (ICML 2025): https://arxiv.org/abs/2501.16007
- Keylime, measured boot: https://keylime.readthedocs.io/en/v6.4.2/user_guide/use_measured_boot.html
- Microsoft, GPU paravirtualization: https://learn.microsoft.com/windows-hardware/drivers/display/gpu-paravirtualization
