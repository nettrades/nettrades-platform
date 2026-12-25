# Installing a GPU worker

A **GPU worker** is a Linux computer that lends its GPUs to a Coordinator. The Coordinator splits a model that is too big for one computer across several, using llama.cpp's RPC (ADR-024). On the worker, the NODE daemon runs in the **worker role** (ADR-047): it starts one `rpc-server` per GPU and sends signed heartbeats that report the GPUs and the `rpc-server` addresses.

## Before you start

- **The worker** runs Ubuntu 22.04 or 24.04, or Debian 12, with a copy of this repository. It needs internet access during the install, to fetch llama.cpp, the GPU toolkits and Go.
- **The Coordinator** runs with NODE TLS set up (`scripts/init-node-tls.sh`). Its NODE listener (port 8443 on `HUB_BIND_IP`) must be reachable from the worker.
- **The network:** the two computers share a private network (LAN), or the worker has a WireGuard configuration for the Coordinator's network.

## 1. On the Coordinator: create an enrolment token

```bash
./scripts/configure-hub-for-spokes.sh --out=worker-token.txt
```

- The script writes one **join token** to `worker-token.txt`, mode 600. It holds the single-use enrolment token and the certificate of the Coordinator's NODE authority.
- It prints the Coordinator's fingerprint and the command to run on the worker. It never prints the token.
- The token expires after an hour (`--ttl=SECONDS` sets 60 to 86400 seconds). It can be used once, and the Coordinator keeps only its hash.

Copy the file to the worker, for example with `scp`, and keep it private.

## 2. On the worker: install

```bash
sudo ./scripts/install-spoke.sh --coordinator=<COORDINATOR> --token-file=worker-token.txt
```

`<COORDINATOR>` is a host name or IP address, or `https://HOST:PORT`. Port 8443 is used when none is given. The installer goes through these steps:

1. It installs the build tools and the toolkit for each GPU it finds: CUDA, ROCm or oneAPI.
2. It builds `rpc-server` from the pinned llama.cpp release, with a backend for every GPU.
3. It builds the NODE daemon from this repository and installs it as `/opt/nettrades/node/nettrades-node`:
   - Go is the exact version `go.mod` names (`GOTOOLCHAIN=auto`);
   - every module is checked against `go.sum` and the Go checksum database.
4. It enrols the computer. `nettrades-node enrol` reads the token from standard input, shows the Coordinator's fingerprint, and pins the Coordinator's certificate. The token is not kept. The enrolment and the NODE's private key are stored in `/var/lib/nettrades/node`, which only root can read.
5. It installs and starts the system service `nettrades-node`, in the worker role:
   - each `rpc-server` runs under the `nettrades-rpc` account;
   - it listens on one private address;
   - a firewall rule admits only the Coordinator (#196).
6. It waits until the Coordinator accepts a signed heartbeat, then reports success.

An older install, the Python agent (`nettrades-spoke.service`), is stopped and removed, together with its configuration.

### Options

| Option | Use |
|---|---|
| `--rpc-host=IP` | The address `rpc-server` listens on. Default: the WireGuard address, or this computer's address on the route to the Coordinator. It must be private. |
| `--rpc-port=PORT` | The first `rpc-server` port (default 50052). Further GPUs use the next ports. |
| `--rpc-allow=IP` | The only address `rpc-server` admits, when the Coordinator connects from an address other than the one in its URL. |
| `--wireguard-config=FILE` | The worker's WireGuard configuration (wg-quick format, mode 600). It is installed as the interface `nettrades` and started at boot. `rpc-server` then listens on its address. |
| `--node-name=NAME` | The name shown on the Coordinator (default: the host name). |
| `--skip-build` | Reuse an `rpc-server` already built from the pinned release. |

Running the installer again without `--token-file` updates the worker and keeps its enrolment. To enrol it again:
1. remove the NODE on the Coordinator;
2. delete `/var/lib/nettrades/node/coordinator.json`;
3. run the installer with a new token.

### AMD GPUs that ROCm doesn't list

Some consumer cards, for example RDNA2 (gfx1031), work only with `HSA_OVERRIDE_GFX_VERSION` set. The installer sets it in the service when every AMD GPU found needs the same value. When they need different values, it warns you and sets none.

## 3. Check

```bash
systemctl status nettrades-node
curl -s http://127.0.0.1:47800/health | jq .coordinator
```

`last_ok` is the time of the last heartbeat the Coordinator accepted. The worker also appears in the Coordinator's NODE list with its `rpc_backends`.

## 4. Add it to a cluster

A worker computes nothing until an administrator adds it to an RPC cluster and starts that ([RPC clusters](rpc-clusters.md)). From then on the cluster's model fills the memory it offers: a model of the computer's own doesn't fit beside it.

## Stopping a worker

`systemctl stop nettrades-node`, a shutdown or a restart first *drains* the worker:

1. The daemon tells the Coordinator the worker is stopping (a heartbeat marked `draining`). The Coordinator sends it no new work.
2. `rpc-server` keeps running for up to 30 seconds, so work already on it can finish. The firewall check goes on in that time.
3. Then `rpc-server` and the daemon stop.

Work still running after the 30 seconds is lost, and the person has to ask again: llama.cpp can't move a running answer to another computer. To change the wait, add `--drain-seconds N` (0 to 40) to `ExecStart` in `/etc/systemd/system/nettrades-node.service`, then run `systemctl daemon-reload`. The unit allows 90 seconds for the stop (`TimeoutStopSec=90`).

If the Coordinator can't be reached, the daemon still waits, then stops. The Coordinator stops sending work once the heartbeats stop.

## Not yet covered

- **Computers without a graphics card:** they can run `rpc-server` on the processor, but a cluster doesn't use them yet.
- **Discovery:** a worker can't find its Coordinator by DNS or mDNS yet (ADR-048 decision 1). It is given the address.
- **WireGuard:** the daemon doesn't manage WireGuard on Linux. `--wireguard-config` takes a configuration the administrator made.
- **Number of `rpc-server` processes:** there is one per GPU, with no cap. To use fewer GPUs, hide the others with `CUDA_VISIBLE_DEVICES` or `HIP_VISIBLE_DEVICES` in the service.
