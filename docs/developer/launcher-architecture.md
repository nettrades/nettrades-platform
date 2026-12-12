# Launcher Architecture

The NETTRADES Launcher (Electron) is the primary entry point. It operates in two modes.

## 1. Local Mode (Default — the mass-market Node)

- **Install:** signed `.exe` / `.dmg` / `.AppImage` / `.deb`. No Docker, no WSL, no repo clone.
- **State:** SQLite WAL (`~/.nettrades/node.db`) — `journal_mode = WAL`, `synchronous = NORMAL`, 5s busy timeout.
- **Secrets:** OS keychain (DPAPI / Keychain / Secret Service).
- **Inference:** spawns the bundled `nettrades-node` daemon (Go) from `~/.nettrades/bin/`. The daemon spawns `llama-server` (arguments as an array, never a shell string). The Launcher polls the daemon's `/health` until ready.
- **UI:** serves `nettrades-ui` on `127.0.0.1:3002`.
- **First run:** creates `node.db`, generates a local admin token (shown once), launches the model catalog. Zero prompts.

## 2. Coordinator Mode (Enterprise)

- The user provides a Coordinator URL (e.g., `https://ai.company.com`).
- The Launcher acts as a thin client, authenticating via OIDC/API Key.
- Inference requests route to the Coordinator's LangGraph API, which handles RBAC and load balancing.

## Hardware Detection & Admission Control

The Go daemon probes hardware (NVML for NVIDIA, `rocm-smi` for AMD, sysfs for Intel, IOKit for Apple) and reports VRAM to the Launcher. The Launcher displays a green/amber/red badge.

**Crucial invariant:** the Launcher refuses to start a model that would exceed detected VRAM (Weights + KV Cache) unless the user explicitly overrides it.

## Update Mechanism

`electron-updater` checks GitHub Releases every hour. The update manifest is signed. On Windows, the updater re-runs the installer silently. On macOS, the DMG is notarized; auto-update requires notarization.