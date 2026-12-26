# What a Coordinator needs

The smallest set of services with which a Coordinator works. The installation starts more: [Coordinator on one server](single-vm-deployment.md) has all of them.

| Service | Purpose |
|---|---|
| `langgraph-server` | API, AI Router, agents, registry of computers |
| `postgres` | The databases `nettrades_infra`, `checkpoints` and `keycloak` |
| `valkey` | Web sessions |
| `openbao`, `openbao-unseal` | Secrets (ADR-022) |
| `keycloak` | Sign-in (ADR-034) |
| `nettrades-ui`, `traefik` | Chat and administration in the browser |

It needs no engine of its own: NODEs or [registered engines](inference-providers.md) can answer. It needs no business system either: an administrator [connects an ERP or CRM](../user/business-systems.md) on the screen, at any time and without a restart. Whether one is connected, absent or away changes nothing else.

## Deployment targets
- **Ubuntu (native):** Docker Engine or Podman. Direct host networking. **No port forwarding needed.**
- **Windows 11 (mirrored):** Docker Desktop or Podman with `networkingMode=mirrored`. **No port forwarding needed.**
- **Windows 10 (NAT):** Docker Desktop or Podman. Requires a small `netsh portproxy` helper for LAN access (separate from the Node daemon).
- **macOS:** Podman Desktop (free) or Docker Desktop (paid). Podman uses `gvproxy` for port forwarding; Docker uses `vpnkit` (more seamless).
- **Edge (Jetson Orin Nano):** Native Docker Engine on ARM64. **No port forwarding needed.**