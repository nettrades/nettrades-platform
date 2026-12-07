# Launcher Architecture

The NETTRADES Launcher (Electron) is the primary entry point for the desktop experience. It operates in two modes.

## 1. Local Mode (Default — the mass-market Node)

- **Install:** signed `.exe` / `.dmg` / `.AppImage`. No Docker, no WSL, no repo clone.
- **State:** SQLite WAL (`~/.nettrades/node.db`) — `journal_mode = WAL`, `synchronous = NORMAL`, 5s busy timeout.
- **Secrets:** OS keychain (DPAPI / Keychain / Secret Service).
- **Inference:** spawns the bundled `llama-server` binary from `~/.nettrades/bin/` as a sidecar. Arguments are passed as an array — never a shell string. The Launcher polls `/health` until ready and keeps a stderr tail for diagnostics.
- **UI:** serves `nettrades-ui` on `127.0.0.1:3002`.
- **First run:** creates `node.db`, generates a local admin token (shown once, Jupyter/Ollama pattern), launches the model catalog. Zero prompts.

## 2. Coordinator Mode (Enterprise)

- The user provides a Coordinator URL (e.g., `https://ai.company.com`).
- The Launcher acts as a thin client, authenticating via OIDC/API Key.
- Inference requests route to the Coordinator's LangGraph API, which handles RBAC and load balancing across the cluster.

## Hardware Detection & Admission Control

Before allowing a model download, the Launcher probes hardware (via `nvidia-smi`, `rocm-smi`, or `system_profiler`). It calculates VRAM (Weights + KV Cache) and displays a green/amber/red badge.

**Crucial invariant:** the Launcher refuses to start a model that would exceed detected VRAM (preventing swap/OOM) unless the user explicitly overrides it.

## Update Mechanism

`electron-updater` checks GitHub Releases (or S3) every hour. The update manifest is signed. On Windows, the updater re-runs the installer silently. On macOS, the DMG is notarized; auto-update requires notarization.