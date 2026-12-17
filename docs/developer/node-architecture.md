# NODE Architecture

## What the NODE is
A native desktop application that runs a private AI model on the user's own hardware. No Docker, no WSL, no repo clone. The user downloads an installer, runs it, and starts chatting—the same experience as LM Studio.

## What runs on the NODE
Three processes:
1. **`nettrades-node`** — the Go daemon. Ships in the installer.
2. **`llama-server`** — the inference engine. Ships in the installer.
3. **The Electron Launcher** — the GUI. Ships in the installer.

The Launcher spawns the daemon. The daemon spawns `llama-server`. Python is not present.

A NODE can also be a **GPU worker**: it lends its GPUs to a model split
across computers by running `rpc-server` (ADR-024). Today that role is
`scripts/spoke-agent.py`. The proposed ADR-047 moves it into the Go daemon,
so one signed daemon runs every NODE role: the engine, the GPU worker,
modules and WireGuard (#181).

## What the Go daemon does (and does not do)
**Go daemon:**
- Spawns and supervises `llama-server` (`os/exec`, context cancellation).
- Collects GPU/VRAM telemetry (NVML, `rocm-smi`, sysfs, IOKit).
- Manages the WireGuard tunnel (kernel `wgctrl` on Linux, userspace `wireguard-go` on Windows/macOS).
- Exposes `127.0.0.1:<port>` HTTP API for the Launcher.
- Registers as a systemd unit, Windows Service, or launchd plist.

**Go daemon does NOT:**
- Run the LangGraph supervisor.
- Talk to Odoo or any connector. A NODE talks only to its Coordinator
  (ADR-043, proposed).
- Serve the admin console.
- Run fine-tuning.
- **Do WSL port forwarding** (the NODE runs natively, no WSL).

## IPC between the Launcher and the daemon
The Launcher talks to the daemon over `127.0.0.1:<port>` HTTP, with a token generated on first run and stored in the OS keychain. Endpoints:
- `POST /v1/chat/completions` — OpenAI-compatible, forwarded to `llama-server`.
- `GET /v1/models` — list downloaded models.
- `POST /v1/models/download` — download a model.
- `GET /v1/gpus` — GPU/VRAM telemetry.
- `POST /v1/shutdown` — graceful shutdown of the daemon and `llama-server`.

The Launcher never runs `bash -c` and never interpolates user input into shell commands (README-AGENT rule 20).

## Data
- SQLite at `~/.nettrades/node.db`, WAL mode.
- Models at `~/.nettrades/models/`.
- Binaries at `~/.nettrades/bin/`.
- Secrets in the OS keychain.

Proposed (ADR-048): on shared computers, such as a university computer room,
the service and the model store become machine-wide on every operating
system, and NODEs download models from their Coordinator's cache. A person's
chats belong to their signed-in account, not to the computer.

## OS service integration
- Linux: systemd unit `nettrades-node.service`.
- macOS: launchd plist `~/Library/LaunchAgents/ai.nettrades.node.plist`.
- Windows: Windows Service `NETTRADES Node`.

Installer registers the service. Uninstaller removes it.

## Model selection
Standalone NODE: the user selects a model from the in-app catalog.
Joined NODE (enrolled with a Coordinator): the Coordinator's policy selects the model for governed requests. The NODE can still serve local requests on its own model. The Launcher displays the mode clearly: "Local mode — you choose the model" vs. "Governed mode — your Coordinator chooses the model."

## Security
- Daemon binds only to `127.0.0.1` (never `0.0.0.0`).
- API token generated on first run, stored in OS keychain, never logged.
- WireGuard private key generated on the NODE, never leaves.
- Model downloads verified by checksum (SHA-256).
- Signed installer (see ADR-026).
- **Application keys** (ADR-044, proposed; #178): other applications on the
  computer, such as an editor, call the NODE with their own `ntk_` key,
  created and revoked in the Launcher and stored hashed. A key is required on
  every call. Serving to the local network is opt-in, and needs a key and
  TLS.
- **MCP host** (ADR-044, proposed): the NODE's chat can use local MCP servers
  that the person approves. It is off by default, and those servers are never
  reachable through the NODE's API.

## Host safety
A NODE runs on someone's computer, so it must never make that computer
unusable. The design is `node-host-safety.md` (PR #170; ADR-046,
proposed).
- **Always on (merged, #176):** a GPU memory reserve through llama.cpp's
  `--fit` and `--fit-target` (more on a GPU that drives a display), small GPU
  batches on a display GPU, low CPU priority with cores left for the person,
  and a memory cap, with the engine stopped first when memory runs out.
- **Planned (#173 to #175):** the Shared, Available and Paused modes, quiet
  hours, and every setting adjustable in the Launcher, and on the
  Coordinator for an organisation. No record of anyone's activity is kept.

## Joining a Coordinator
- **Merged (#167), Coordinator side:** an admin issues a single-use enrolment
  token. The NODE makes a key pair and signs its requests and heartbeats
  (ADR-034 decision 9).
- **Planned:** the daemon's enrolment client (#181). Proposed by ADR-048:
  - the NODE finds its Coordinator by configuration, a DNS service record or
    mDNS;
  - the dashboard lists "found, not enrolled" computers;
  - NODEs are added by pairing code or by a fleet token for a whole room.

## Build and release
- `goreleaser` cross-compiles for `linux/amd64`, `linux/arm64` (Jetson), `darwin/arm64`, `windows/amd64`.
- Signed binaries published to GitHub Releases.
## Current implementation notes (issue #70, December 2026)

The sections above describe the target design. This section records what the
code in `nettrades-netsvc/` and `launcher/` does **today**, so nobody relies
on a capability that does not exist yet. Where the two disagree, this section
is correct for the current code.

### Names and locations

| Item | Today |
|---|---|
| Daemon binary | `nettrades-netsvc` (`.exe` on Windows). The rename to `nettrades-node` is not done; installer scripts still use the old name. |
| Windows service | SCM name `NETTRADESNetSvc` (kept for the installer scripts), display name "NETTRADES Node". |
| Installed binaries | `~/.local/share/nettrades-node/bin` (Linux), `~/Library/Application Support/NETTRADES/node/bin` (macOS), `%ProgramFiles%\NETTRADES\NODE` (Windows service). Not `~/.nettrades/bin`. |
| Models | `<data dir>/models`: `~/.local/share/nettrades-node/models`, `~/Library/Application Support/NETTRADES/node/models`, `%LOCALAPPDATA%\NETTRADES\node\models` (per user) or `C:\ProgramData\NETTRADES\node\models` (Windows service). |
| SQLite `node.db` | **Not implemented.** The daemon keeps no database. |
| API address | `127.0.0.1:47800` by default (`--addr`, loopback only; non-loopback is refused at startup). |

### API

`GET /health` (no token), `GET /v1/gpus`, `GET /v1/models`,
`POST /v1/models/download`, `GET /v1/models/download/{id}`,
`POST /v1/chat/completions` (OpenAI-compatible, streamed through),
`POST /v1/shutdown`, `GET /v1/wireguard`, `POST /v1/wireguard/install`,
`POST /v1/wireguard/{start,stop,uninstall}`. Every `/v1` route needs
`Authorization: Bearer <token>`; requests with an `Origin` header or a
non-loopback `Host` are refused.

### Token

64 hex characters from `crypto/rand`. Stored in the macOS Keychain, the
Linux Secret Service (`secret-tool`; install `libsecret-tools`), or Windows
DPAPI (`%LOCALAPPDATA%\NETTRADES\node-token.dpapi`). Without a keychain it
falls back to a 0600 file and the Launcher shows a warning. The Windows
service, which runs as LocalSystem, uses `C:\ProgramData\NETTRADES\node\token`
in a directory locked to SYSTEM, Administrators and the `--grant-user`
account. The locations are one contract shared by Go and the Launcher
(`nettrades-netsvc/internal/secrets/testdata/contract.json`).

### GPU telemetry

Uses the vendor tools rather than NVML/IOKit bindings, so the daemon stays a
static, cgo-free binary: `nvidia-smi`, `rocm-smi --json`, sysfs for Intel,
`system_profiler` for Apple. Results are cached for 3 s, and each detection is
capped at 8 s. A value of `-1` means unknown (for example free VRAM on Apple
unified memory). **VRAM-based admission control is not implemented yet**: the
daemon does not refuse a model that will not fit.

### Engine

One `llama-server` (pinned llama.cpp build, `launcher/node-runtime.lock.json`,
Vulkan on x64 Linux/Windows, Metal on Apple, CPU on Linux arm64) per NODE,
bound to `127.0.0.1` on a random port. The model is chosen per request; a
different model swaps the process (ending any stream from the previous one).
A missing model is an error and is never substituted. `-ngl 99` is used when
a discrete GPU or Apple Silicon is detected, `-ngl 0` otherwise; `--llama-arg`
overrides both.

### Model downloads

HTTPS only. A SHA-256 is required unless the request sets `allow_unverified`
(the Launcher must ask the user first). Connections to loopback, private,
link-local, CGNAT and reserved addresses are refused at dial time, for
redirects too. Environment proxies are not used. Partial files are removed on
failure.

### WireGuard

Managed by the daemon **only on Windows**, and only when the daemon runs as
the service (installing a tunnel needs Administrator rights). Elsewhere the
API answers 501. Linux `wgctrl` and macOS `wireguard-go` are not implemented.
The configuration, including the private key, is supplied by the caller and
validated field by field. The design above says "WireGuard private key
generated on the NODE" — that is **not** how it works today.

### Service install and update

The Launcher's "Run at startup" button (or `nettrades-netsvc install`) copies
the bundle to the stable location above and registers:

- **Linux:** a systemd **user** unit. It stops at logout unless
  `loginctl enable-linger <user>` is set.
- **macOS:** a LaunchAgent (runs while logged in).
- **Windows:** a service (one UAC prompt).

Re-running install updates in place: it stops the service, swaps the
directory and restarts. The Launcher offers "Update service" when the
installed version differs from the bundled one. The Windows installer also
removes the old WSL `portproxy` and firewall rules.

### Supported platforms (measured, December 2026)

| Bundle | Engine | Runs on | How it was checked |
|---|---|---|---|
| `linux-x64` | upstream llama.cpp Vulkan build | glibc 2.34+ with OpenSSL 3: Ubuntu 22.04+, Debian 12, RHEL 9, Fedora | Loaded and chatted with Ubuntu 22.04's and 24.04's own C/C++ libraries; refuses with a clear message on Ubuntu 20.04 (glibc 2.31) |
| `linux-arm64` | **built from source** (`scripts/build-llama-arm64.sh`: GCC 12 against an Ubuntu 22.04 sysroot of pinned packages; needs at most glibc 2.34 / GLIBCXX_3.4.30; no OpenSSL, no web UI), CPU only, CPU variants armv8.0–armv8.6 | glibc 2.35+: Ubuntu 22.04+ including Jetson JetPack 6 (Raspberry Pi OS 64-bit bookworm has glibc 2.36, so it should work; not tested) | Real daemon + engine chatted under QEMU with Ubuntu 22.04's and with 24.04's own libraries. The upstream arm64 binary needs glibc 2.38 and does not load on 22.04 |
| `mac-arm64` | upstream Metal build | macOS 13.3+ on Apple Silicon | Static check of load commands only; never executed |
| `win-x64` | upstream Vulkan build + app-local Visual C++ runtime | Windows 10/11 x64 | Static check of import tables only; never executed (Wine cannot run in the test sandbox) |

The daemon itself is a static Go binary and has no C library dependency.
`llama-server` only listens on 127.0.0.1, requires a random per-run API key
that only the daemon holds (`--api-key-file`, kept under `<data dir>/run`),
and runs with `--no-ui`.
`scripts/check-node-bundle.py` enforces these floors at build time, and the
daemon's engine preflight (`engine_check` in `GET /health`) explains in plain
words when an engine cannot start on a machine.

### Not done yet

The following are not implemented:

- Signed and notarised installers (ADR-026): the bundled `.dylib`/`.dll`
  files must be signed with the app.
- The `nettrades-node` rename.
- The SQLite store.
- VRAM admission.
- WireGuard on Linux and macOS.
- Streaming chat to the Launcher UI (IPC returns complete responses).
- An Intel macOS bundle (`mac-x64`).
- A CUDA engine for Jetson GPUs (the arm64 engine is CPU only).
- `goreleaser`: bundles are built by `scripts/build-node-bundle.sh`.
- The enrolment client and the GPU worker role in the daemon (#181).
- Application keys (#178).
- Host-safety modes and settings (#173 to #175).
- Discovery, pairing codes, fleet tokens and the model cache (ADR-048,
  proposed).
