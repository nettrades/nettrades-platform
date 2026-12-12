# Node Architecture

## What the Node is
A native desktop application that runs a private AI model on the user's own hardware. No Docker, no WSL, no repo clone. The user downloads an installer, runs it, and starts chatting—the same experience as LM Studio.

## What runs on the Node
Three processes:
1. **`nettrades-node`** — the Go daemon. Ships in the installer.
2. **`llama-server`** — the inference engine. Ships in the installer.
3. **The Electron Launcher** — the GUI. Ships in the installer.

The Launcher spawns the daemon. The daemon spawns `llama-server`. Python is not present.

## What the Go daemon does (and does not do)
**Go daemon:**
- Spawns and supervises `llama-server` (`os/exec`, context cancellation).
- Collects GPU/VRAM telemetry (NVML, `rocm-smi`, sysfs, IOKit).
- Manages the WireGuard tunnel (kernel `wgctrl` on Linux, userspace `wireguard-go` on Windows/macOS).
- Exposes `127.0.0.1:<port>` HTTP API for the Launcher.
- Registers as a systemd unit, Windows Service, or launchd plist.

**Go daemon does NOT:**
- Run the LangGraph supervisor.
- Talk to Odoo or any connector.
- Serve the admin console.
- Run fine-tuning.
- **Do WSL port forwarding** (the Node runs natively, no WSL).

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

## OS service integration
- Linux: systemd unit `nettrades-node.service`.
- macOS: launchd plist `~/Library/LaunchAgents/ai.nettrades.node.plist`.
- Windows: Windows Service `NETTRADES Node`.

Installer registers the service. Uninstaller removes it.

## Model selection
Standalone Node: the user selects a model from the in-app catalog.
Joined Node (enrolled with a Coordinator): the Coordinator's policy selects the model for governed requests. The Node can still serve local requests on its own model. The Launcher displays the mode clearly: "Local mode — you choose the model" vs. "Governed mode — your Coordinator chooses the model."

## Security
- Daemon binds only to `127.0.0.1` (never `0.0.0.0`).
- API token generated on first run, stored in OS keychain, never logged.
- WireGuard private key generated on the Node, never leaves.
- Model downloads verified by checksum (SHA-256).
- Signed installer (see ADR-026).

## Build and release
- `goreleaser` cross-compiles for `linux/amd64`, `linux/arm64` (Jetson), `darwin/arm64`, `windows/amd64`.
- Signed binaries published to GitHub Releases.