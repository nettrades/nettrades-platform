
# Launcher Architecture

The NETTRADES Launcher (Electron) is the primary entry point for the desktop experience. It operates in two modes:

## 1. Local Mode (Default)
- **State:** SQLite (`~/.nettrades/node.db`)
- **Secrets:** OS Keychain (DPAPI / Keychain / Secret Service)
- **Inference:** Spawns native `llama-server` binaries directly on the host OS.
- **UI:** Serves `nettrades-ui` on `127.0.0.1:3002`.

## 2. Coordinator Mode (Enterprise)
- The user provides a Coordinator URL (e.g., `https://ai.company.com`).
- The Launcher acts as a thin client, authenticating via OIDC/API Key.
- Inference requests are routed to the Coordinator's LangGraph API, which handles RBAC and load balancing across the cluster.

## Hardware Detection & Admission Control
Before allowing a model download, the Launcher runs a hardware probe (via `nvidia-smi`, `rocm-smi`, or `system_profiler`). It calculates the VRAM requirement (Weights + KV Cache) and displays a green/amber/red indicator.
**Crucial Invariant:** The Launcher will refuse to start a model that will exceed the detected VRAM (preventing swap/OOM crashes), unless the user explicitly overrides it.