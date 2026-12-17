# Selling spare capacity while in 100% Sovereign AI

Design proposal for [#201](https://github.com/nettrades/nettrades-platform/issues/201). **Status: proposed.** Nothing here is decided until the maintainer accepts it. Any ADR text it needs is prepared separately, because `DECISIONS.md` is human-only.

**Corrected on 2026-12-17.** Selling is limited to what the sandbox can protect. Security and data privacy come before selling: where they can't be guaranteed, nothing is sold. The first version had three things this version removes:

- selling requests on hardware gVisor can't sandbox, under reduced rights;
- selling some of a computer's GPUs while the organisation's own work ran on the others;
- selling from computers people use.

## Summary: what this proposes

1. **Buyers' work always runs in a gVisor sandbox. There is no weaker fallback.** gVisor runs on Linux, and it runs GPU work only on NVIDIA GPUs whose host driver version the installed `runsc` release supports. So only these can be sold:
   - Linux computers with NVIDIA GPUs on the NETTRADES tested list (section 6);
   - Linux computers without GPUs, for small models and batch work.
2. **These are never sold:**
   - Windows and macOS computers;
   - AMD, Intel and Apple GPUs;
   - NVIDIA GPUs or drivers that aren't on the tested list;
   - computers people use;
   - computers whose state can't be verified.
3. **Whole computers.** A computer serves the organisation or buyers, never both at once.
   - Before a computer is sold, the organisation's work on it stops, and the organisation's data is cleared from it.
   - Before it returns to the organisation, it is cleaned, and its state is verified by TPM measured boot.
4. **Only NETTRADES code runs, never the buyer's.** Requests come first: buyers send API requests to catalogue models. Containers come second, on the same computers and in the same sandbox, and they are only containers that NETTRADES builds and signs. Buyers bring their model weights and data, never their own container images or code (section 4.2).
5. **At any time the administrator chooses.** A gVisor sandbox uses memory and CPU only while it runs, and the GPU stays with the host's driver. So a computer can move between the organisation's own work and sold work in minutes. A virtual machine with GPU passthrough takes the GPUs away from the host for as long as it exists (section 5).
6. **The organisation's own work always comes first.** Selling follows the administrator's schedule, or "whenever spare". It always keeps a reserve, and it gives capacity back when the organisation needs it.
7. **The mode doesn't change.** 🔴 100% Sovereign AI still means all of the organisation's own requests go to local GPUs, and external APIs are disabled. Selling brings other organisations' requests in. None of the organisation's own requests, and none of its data, go out (ADR-045 decision 8).

## 1. The use case

An organisation keeps its operational mode at 🔴 **100% Sovereign AI** because its own data must stay on its own network. It has spare capacity and wants other organisations to use it through the NETTRADES GPU marketplace.

- **Which hardware:** only what the sandbox can protect (summary, points 1 to 3). An example is data-centre servers with H100 or H200 GPUs on Linux, which run the organisation's NVIDIA Dynamo during the day.
- **When:** at any time the administrator chooses. That can be fixed windows (overnight, weekends, holidays), or whenever capacity is spare.

The rules this rests on, all proposed in the DECISIONS.md update:

- **ADR-045 decision 8:** the mode limits where the organisation's own requests go. Selling is a separate choice of the administrator, off by default, and possible in any mode.
- **ADR-037 notes d to f:**
  - reserved and interruptible listings;
  - a data-processing agreement with every listing;
  - selling limited to what the sandbox can protect, and sold capacity kept apart from the seller's own work, network and data;
  - verified locations (#203).
- **ADR-046:** NODE host safety on computers people use. Those computers are never sold (section 6).

## 2. What the code has today

| Area | What exists | Where | Use for selling |
|---|---|---|---|
| NODE engine | The daemon starts `llama-server` bound to 127.0.0.1, with its own API key file and no web UI, from the bundle's directory | `nettrades-netsvc/internal/engine/engine.go` | The selling engine is a second, separate instance of the same manager, always started in gVisor |
| Safety limits | Always on: a GPU memory reserve, short GPU batches when a display is driven, low priority, a memory cap | `nettrades-netsvc/internal/hostsafety/` | Applied to the selling engine too |
| Host-safety modes | Paused, Shared and Available, with quiet hours: designed, not built | `node-host-safety.md`, ADR-046, #173 to #175 | For computers people use, which are never sold |
| GPU detection | NVIDIA, AMD, Apple and Intel, with the NVIDIA driver version | `nettrades-netsvc/internal/gpu/` | Tells the daemon whether the computer can be sold at all (section 6) |
| Model downloads | A SHA-256 is required | `nettrades-netsvc/internal/models/download.go` | Catalogue models with a model identity (ADR-045 decision 2) |
| WireGuard | Configuration limited to the Coordinator's network unless a full tunnel is chosen | `nettrades-netsvc/internal/wgconf/` (PR #198) | Sold work never uses the organisation's tunnel |
| Separate accounts | `rpc-server` runs under its own account | #163 | The pattern for the selling engine's account |
| Buying side | Failover tier 4 (`remote_marketplace`), the `nettrades_ai` provider, and the bridge to the HUB | `src/core/supervisor.py`, `src/core/tools/llm_factory.py`, `src/core/bridge_integration.py` | Unchanged: selling is a separate path |
| Operational mode | Stored on the Coordinator and applied to routing | PR #202 | Unchanged; the selling setting sits next to it |
| gVisor runtime | `RUNTIME_*` settings let a Compose service run under `runsc` | `deploy/docker/.env.example` | Its comment says gVisor can't use GPUs. That is out of date: gVisor's `nvproxy` supports NVIDIA GPUs on Linux (section 3) |
| Odoo prototypes (frozen) | A GPU sharing schedule (days, start and end, minimum free VRAM, automatic switch to public, payment mode); "internal" and "public" pools with a Docker or gVisor runtime; a field for confidential-computing capabilities | `odoo-modules/nettrades_gpu_admin/` | The ideas carry over to the Coordinator and the HUB. The code doesn't (ADR-037 decision 6) |

**Not built yet:**

- the HUB and its marketplace (roadmap M6);
- the provider registry (#180);
- application keys (#178, #179);
- the firewall rule (#196);
- TLS pinning (#192);
- signed Linux updates (#193);
- data residency (#203);
- the measured-boot checks.

## 3. What others do

| Who | What they do | What we take |
|---|---|---|
| Anthropic | Code Claude runs in claude.ai runs in an ephemeral gVisor container on isolated infrastructure. Cowork uses a full VM, because non-technical users can't judge commands. Each allowed outbound destination is treated as "a capability grant". | gVisor for untrusted code; outbound allow-lists kept minimal |
| Modal | Runs over 40 million gVisor containers a day, including GPU inference and multi-node training. NVIDIA GPUs go through `nvproxy`; it supports NVLink and NCCL, and InfiniBand through `rdmaproxy`. | gVisor with GPUs works at scale, multi-GPU included |
| Google GKE Sandbox | gVisor with NVIDIA GPUs: CUDA only. H100 and A100 are generally available; H200, B200 and RTX PRO 6000 are in preview. Google advises against GPU time-sharing between sandboxed pods. | Whole GPUs per sandbox; test H200 and B200 |
| gVisor | Runs on Linux. GPU support (`nvproxy`) is NVIDIA only. The host driver version must be on the list of the installed `runsc` release (`runsc nvproxy list-supported-drivers`); other versions don't start. Officially tested GPUs: T4, A100, A10G, L4 and H100. Compute and utility capabilities by default. No MIG. It adds no hardware isolation beyond what the NVIDIA driver sets up. | Which hardware can be sold at all (section 6); whole computers (section 8) |
| SaladCloud | Runs containers on consumer Windows PCs inside a Linux environment (WSL2) that it manages. Images are encrypted, workloads are monitored at runtime, and inbound connections are off. It states that some regulated data is out of scope. | Not followed: gVisor can't sandbox GPU work on Windows, and computers people use are never sold (section 6) |
| Vast.ai, RunPod | Separate "community" hosts from "secure" data-centre tiers. RunPod says community hosts keep access to the containers they run. Both recommend the secure tier for sensitive data. | Trust classes matter to buyers (ADR-037) |
| NVIDIA confidential computing | H100 and H200 in confidential-computing mode, inside a confidential VM, attested through NVIDIA's attestation service. 8-GPU HGX boards use "protected PCIe" mode. Measured overhead is small, and smaller for large models. | An optional offer for reserved listings, if buyers' work can still run in gVisor inside the VM (section 4.3) |
| NVIDIA GPU Operator with Kata | GPUs are bound to `vfio-pci`, and the host must not load the NVIDIA driver. All of a node's GPUs go to one VM. NVIDIA recommends allowing up to 20 minutes for a VM to start. | Why VMs don't suit "any time" selling (section 5) |
| OpenRouter (a request marketplace) | Buyers filter providers by data policy (no retention, no training), quantisation, price and region. | Buyers' filters in placement |
| vLLM | A per-request `cache_salt` stops one tenant's cached prompts being reused for another. | Per-buyer cache isolation |
| llama.cpp server | The prompt cache is kept per slot and reused by matching prefix. The slot-state endpoint can show prompts and can be turned off. | Per-buyer cache rules for `llama-server` |
| TOPLOC (ICML 2025), DiFR | Check that a provider serves the model and precision it claims. | Checking that sellers serve what they list (section 12) |
| Keylime | Remote attestation of TPM measured boot. | Checking computers before they return to own work |

## 4. The offers (point 1 of #201)

Both offers run only on the computers that can be sold (section 6), and always in a gVisor sandbox.

### 4.1 Requests (the default)

- **What buyers get:** the OpenAI and Anthropic API formats (ADR-044 decision 5) for catalogue models, through the HUB.
- **What runs on the seller's side:**
  - the NETTRADES engine from the signed release, in a gVisor sandbox: `llama.cpp` on NODEs, and vLLM or SGLang on servers. NVIDIA Dynamo across several computers is offered only after it has been tested in gVisor (section 16);
  - catalogue weights, checked by SHA-256 (model identity, ADR-045 decision 2).

  Buyers choose the model, never the engine, the weights or the chat template.
- **Why it is the default:** no buyer code runs, the engine and the model are known, and it matches what most buyers want: an API key, not a machine.

Rules for the selling engine:

- **Its own instance:** its own OS account, model cache, port and key, separate from the organisation's own engine.
- **Always in a gVisor sandbox,** with only the `compute` and `utility` GPU capabilities. If the sandbox can't start, nothing is sold. A computer is never sold without it.
- **No reuse of cached prompts between buyers:**
  - vLLM: a `cache_salt` per buyer;
  - `llama-server`: prompt caching off between buyers, and the slot-state endpoint off.
- **No logging of request content.** Metering keeps counts only.
- **Fixed limits per request:** context length, output tokens and time.
- **The engine never runs tools or fetches anything.** Tool calls go back to the buyer as data, as on the NODE's own API.

### 4.2 Containers (second)

- **What buyers get:** batch inference and fine-tuning in a container that NETTRADES builds and signs (for example with vLLM, SGLang or `llama.cpp`), on GPUs set aside for the lease. Buyers bring their model weights, their data and settings. NETTRADES checks the settings against a fixed list.
- **Never the buyer's own container image or code.** Only code that NETTRADES has built and checked talks to the NVIDIA driver, and gVisor's guide says it is much less effective against flaws in that driver. So no buyer images, scripts, plugins or custom GPU kernels are run.
- **Model weights only in formats that hold no code:** `safetensors` and GGUF. Formats that can run code when loaded, such as Python pickle files, are refused.
- **Extra protections, because buyers' weights and data are still untrusted input:**
  - the computer itself, not only the container, is cut off from the organisation's network while sold. It moves to a separate network segment (VLAN and firewall) that reaches only the HUB relay and the HUB's model cache;
  - it is re-imaged after every container lease, and its measured boot is confirmed before the next use;
  - NETTRADES' images are signed and pinned by digest. The computer runs only an image whose signature and digest match.
- **Where:** only on computers that can be sold (section 6), and only with GPUs, never on computers without them.
- **How it runs:**
  - `runsc` with `--nvproxy`, with only the `compute` and `utility` capabilities;
  - whole GPUs only, and never two buyers on one GPU at the same time;
  - images pulled through the HUB;
  - not run as root, with a read-only root filesystem;
  - a per-lease scratch volume, encrypted with a key that is discarded when the lease ends;
  - limits on CPU, memory, disk, number of GPUs and lease length;
  - **driver updates come first.** gVisor needs a driver version from the list of the installed `runsc` release. If an NVIDIA driver update the organisation needs isn't on that list yet, selling pauses on that computer until a gVisor release supports it. The driver update is never held back for selling;
  - its own network namespace: no inbound connections, and outbound connections only to the HUB relay and the HUB's model cache.
- **Later:**
  - several GPUs in one computer (NVLink): gVisor supports this;
  - several computers (InfiniBand): only if buyers need it.

### 4.3 Confidential (optional, later)

- For the `confidential-provider` class (ADR-037): H100, H200 or Blackwell GPUs in confidential-computing mode, inside a confidential VM, attested through NVIDIA's service.
- **Buyers' work still runs in gVisor,** inside the confidential VM. Whether gVisor with GPUs runs there is to be tested (section 16). If it doesn't, this offer isn't built.
- **Where, and to which standard:** the buyer chooses the region and the standard the site must be certified to, such as an ISO standard, a national sovereign-cloud standard or a security standard, from what the buyer's administrator allows (section 10, #212).
- **What it adds:** it is the only offer that protects buyers' data from the seller's own administrators. In the other offers, the data-processing agreement covers that (ADR-037).
- **The cost:** it needs a VM, so it locks the computer for the lease. It suits only **reserved** listings on computers set aside for days or weeks, never "any time" switching.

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

**So:**

- gVisor runs everything that is sold.
- A confidential VM is used only around the sandbox, for the optional confidential offer on reserved listings.
- Hardware gVisor can't sandbox isn't sold (section 6). A VM could hold some of it, but it would lock the GPUs and memory for as long as it exists. That doesn't fit selling at any time.

## 6. Each kind of hardware (point 4 of #201)

Only what gVisor can sandbox is sold. Where security and data privacy can't be guaranteed, the hardware isn't sold, whatever it could earn.

| Hardware | Sold? | Why |
|---|---|---|
| Linux servers with NVIDIA GPUs on the tested list (for example H100 or H200) | Yes: requests and containers, in gVisor. The confidential offer is optional, for reserved listings only | gVisor runs GPU work here through `nvproxy` |
| Linux workstations and NODEs with NVIDIA GPUs on the tested list, that no one uses | Yes, the same | Only when the administrator has marked them as dedicated to computing |
| Linux computers without GPUs, that no one uses | Requests for small models and batch work. Off by default | gVisor runs CPU work on Linux |
| NVIDIA GPUs or drivers not on the tested list | Not until they are on it | The driver version must be on the `runsc` release's list, and each GPU family is tested first |
| NVIDIA GPUs on Windows | No | gVisor doesn't run on Windows. Its GPU support uses the NVIDIA Linux driver's device files, and WSL2 has none: it reaches the GPU through the Windows driver |
| AMD and Intel GPUs | No | gVisor's GPU support is NVIDIA only |
| Apple silicon (macOS) | No | gVisor doesn't run on macOS |
| GPU workers in a split model (`rpc-server`) | No | `rpc-server` isn't sandboxed, and accepts connections only from the Coordinator (#196) |
| Computers people use (any of the above) | Never | Their files and the organisation's credentials are on the same computer, and it can't be re-imaged |
| Computers without TPM measured boot, or that can't be re-imaged | No | Their state can't be verified before the organisation's own work resumes (section 9) |

**The tested list** holds the GPU families and driver versions that NETTRADES has tested with the pinned gVisor release, including GPU reset and memory clearing (section 16). It starts empty: until a family is tested, it isn't sold. The daemon on each computer checks all of this itself, and refuses to sell if any check fails, whatever the Coordinator asks.

## 7. When, how much, and giving capacity back (point 3)

For each pool (a set of computers that can be sold), the administrator chooses:

- **when:** fixed windows (for example 22:00 to 06:00, weekends, holidays), or **whenever spare**;
- **how much:** a reserve always kept for the organisation's own work, for example 2 computers or 20 %;
- **what:** which offers and which models;
- **the listing type:** interruptible (the default) or reserved (ADR-037).

**"Whenever spare"** means all of these hold:

- the organisation's own queue for that pool has been empty for a set time (for example 10 minutes);
- the computer's GPUs are idle;
- no one is signed in to the computer.

**Each computer moves through these states:** own work, clearing, selling, giving back, cleaning, checking, own work.

- **Clearing** happens before a computer is sold. The organisation's work on it stops, and the organisation's data is cleared from it (section 9).
- **Giving back** happens when the organisation's demand returns or the window ends.
  - The pool stops taking new sold requests at once.
  - Requests in progress get a short deadline (for example 60 seconds). After that they fail loudly to the buyer, whose next request goes elsewhere (ADR-007).
  - Containers get a stop notice (for example 30 seconds), then they are stopped.
- **Reserved listings** are not given back early. The reserve covers the organisation's own work.
- **"Stop selling now"** on the Coordinator stops selling at once. If anyone signs in to a computer while it is sold, selling on that computer stops too.
- Because gVisor holds neither the GPU nor the memory, the whole cycle takes minutes. There is no reboot, and no GPU to rebind. Re-imaging, on a schedule or after a failed check, takes longer.

## 8. Keeping sold work apart (point 2)

- **Whole computers.** A computer serves either the organisation or buyers, never both at once. All of a computer's GPUs share one operating system and one GPU driver, and gVisor adds no hardware isolation beyond what the driver sets up. So the organisation's work never runs next to buyers' work.
- **The sandbox.** Buyers' work always runs in gVisor, under its own OS account. It never runs as the daemon, as a person, or as the organisation's engine.
- **A separate engine and files.** Sold work has its own engine instance, model cache and scratch space. It has no access to:
  - the organisation's model store;
  - the organisation's data and logs;
  - the NODE's configuration.
- **No credentials.** Coordinator, OpenBao, WireGuard and application keys are never readable inside. The sandbox holds only a per-lease credential for the HUB relay.
- **A separate network:**
  - its own network namespace, and on servers its own VLAN too;
  - no inbound ports;
  - outbound connections only to the HUB relay and the HUB's model cache;
  - the organisation's WireGuard network is never reachable.

  Before each selling period, the daemon on the computer tests this from inside the sandbox: connections to the organisation's addresses must fail. If the test fails, selling doesn't start.
- **End-to-end encryption** runs from the buyer's Coordinator to the sandbox. The HUB relays the traffic but can't read it (ADR-037).

## 9. Clearing, cleaning and checking (point 2)

**Before a computer is sold** (clearing):

1. Stop the organisation's work on it, and let requests in progress finish.
2. Clear GPU memory: reset the GPU where the GPU and driver support it. Otherwise, rely on the driver's memory clearing, once that has been tested for that GPU family.
3. Delete the organisation's caches and temporary files on it.

**After each container lease, and at the end of each selling period** (cleaning and checking):

1. Stop the sandbox or the selling engine.
2. Clear GPU memory, as in clearing.
3. Discard the scratch volume's key, and delete the caches the sold work used.
4. Check that the computer's binaries and configuration match the signed release (ADR-035, #193).
5. Confirm the boot measurements with TPM measured boot (for example Keylime). Re-image on a schedule, or whenever a check fails.

Only then does the computer return to the organisation's own work. A GPU family whose memory clearing hasn't been tested isn't on the tested list, and a computer that can't do steps 4 and 5 isn't sold.

## 10. Where the hardware is (point 6)

- Each listing records the country and site, and the seller's legal entity.
- NETTRADES verifies the location before the listing can take work that must stay in a jurisdiction (#203).
- **Certified sites, for confidential work (#212):**
  - NETTRADES keeps a catalogue of standards, such as ISO standards, national sovereign-cloud standards and security standards;
  - each listing records its site's certifications, with the issuer, scope and expiry. NETTRADES verifies them, and checks them again over time. An expired, withdrawn or unverified certification takes no work that requires it;
  - the buyer's administrator sets the accepted regions and standards per organisation, workspace and data class. For `trusted-provider` and `confidential-provider` work, the person asking for the work chooses a region and a standard from drop-down lists that show only what the policy allows. For `shareable` work they choose nothing, and the policy applies;
  - the HUB places the work only on listings that match both, and the buyer's Coordinator checks the placement before it sends any content.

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
  - clearing, cleaning and check results.

## 12. Checking that sellers serve what they list

- The HUB sends known prompts at temperature 0, at random times, and compares the results with the reference for that model identity.
- For large volumes, fingerprinting methods such as TOPLOC are to be evaluated.
- In the confidential offer, attestation covers the engine and the model's checksum.
- Reputation, measured throughput and uptime are recorded per provider (ADR-037 decision 4).

## 13. Administration (point 7)

On the Coordinator, a **"Sell spare capacity"** screen:

- **Off by default.** Turning it on needs the administrator and step-up sign-in (ADR-034), and is audited.
- **Only computers that can be sold** can be added to a pool. The administrator marks each one as dedicated to computing. For any other computer, the screen shows the reason the daemon gives, for example "Windows: gVisor doesn't run on Windows" or "GPU family not on the tested list".
- **Per pool:**
  - offers and models;
  - the schedule;
  - the reserve;
  - the listing type;
  - the minimum price;
  - the location (#203).
- **The status of each pool:** own work, clearing, selling, giving back, cleaning or checking, with the last check result.
- **"Stop selling now".**
- It sits next to the operational mode, with the line: "Selling doesn't change where your own requests go."

In the **Launcher** on an enrolled NODE, the selling setting is greyed out, with "Set by your organisation". On a computer people use, it says that this computer is never sold.

**A NODE without a Coordinator:** selling is off for now. ADR-037 has a "verified individual" tier, which can come later, with the same hardware limits.

## 14. Phases

| Phase | Scope | Needs |
|---|---|---|
| 1 | Requests from Linux servers with NVIDIA GPUs on the tested list, with the engine in gVisor; the daemon's check of whether a computer can be sold; clearing, cleaning and measured-boot checks; schedules, the reserve and giving back; the HUB relay, placement and metering | HUB (M6), #180, #178, #179, #192, #193, #196, #203 |
| 2 | Requests from dedicated Linux NODEs with NVIDIA GPUs on the tested list (`llama.cpp` in gVisor) | Phase 1 |
| 3 | Batch inference and fine-tuning in containers that NETTRADES builds and signs, in gVisor, on computers cut off from the organisation's network while sold and re-imaged after every lease. Never the buyer's own images or code | Phase 1 |
| 4 (optional) | The confidential offer on H100, H200 and Blackwell, for reserved listings only, if gVisor runs inside the confidential VM, in the region and on sites certified to the standard the buyer chooses | Phase 3; ADR-037 `confidential-provider`; #212 |

## 15. Tests (from #201's acceptance criteria)

- With the mode at 100% Sovereign AI and selling on, none of the organisation's own requests reach the marketplace or an external API.
- From inside the sandbox, the organisation's network, Coordinator services, databases and secrets can't be reached.
- A computer gVisor can't sandbox can't be sold. That covers Windows, macOS, AMD, Intel and Apple GPUs, and NVIDIA GPUs or drivers not on the tested list.
- A computer people use, or one without TPM measured boot, can't be sold.
- If the sandbox can't start, nothing is sold.
- A computer is never sold while the organisation's work runs on it, and the organisation's data is cleared before it is sold.
- A GPU is cleaned before it returns to the organisation's own work. A computer returns only after its checks pass.
- Selling follows the schedule and keeps the reserve. The organisation's own demand takes capacity back within the notice time.
- Selling is off by default. Turning it off stops new marketplace work at once.
- Requests from two buyers on one engine never reuse each other's cached prompts.
- A seller serving a different model from the one listed is detected by the known-prompt checks.
- Only containers that NETTRADES has signed run, pinned by digest; any other image, and weights in a format that can run code, are refused.
- During a container lease the computer can't reach the organisation's network, even from the host, and it is re-imaged before its next use.
- Confidential work is placed only in the chosen region, on a site with a verified, unexpired certification for the chosen standard.

## 16. To decide or test

1. Requests first and containers second: the maintainer read the design and said it is OK (2026-12-17).
2. Notice times: 60 seconds for requests, 30 seconds for containers?
3. The tested list. For each NVIDIA GPU family and driver, with the pinned gVisor release:
   - whether the GPU resets;
   - whether the driver clears memory between processes outside confidential-computing mode.
4. H200 and B200 with the pinned gVisor release.
5. NVIDIA Dynamo across several computers inside gVisor.
6. Whether gVisor with GPUs runs inside a confidential VM (phase 4).
7. Individuals selling from a NODE without a Coordinator (ADR-037 "verified individual").
8. The licence question (ADR-016, ADR-037 note).
9. Correct the comment in `deploy/docker/.env.example` that says gVisor can't use GPUs.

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
