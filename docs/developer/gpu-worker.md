# Installing a GPU worker

A **GPU worker** is a Linux computer that lends its GPUs to a Coordinator. The Coordinator splits a model that is too big for one computer across several, using llama.cpp's RPC (ADR-024). On the worker, the NODE daemon runs in the **worker role** (ADR-047): it starts one `rpc-server` per GPU and sends signed heartbeats that report the GPUs and the `rpc-server` addresses.

## Before you start

- **The worker** runs Ubuntu 22.04 or 24.04, or Debian 12, with a copy of this repository. It needs internet access during the install, and the driver of its graphics cards. Compilers and toolkits such as CUDA are not needed.
- **The Coordinator** runs with NODE TLS set up (`scripts/init-node-tls.sh`). Its NODE listener (port 8443 on `HUB_BIND_IP`) must be reachable from the worker.
- **The network:** the two computers share a private network (LAN), or the worker has a WireGuard configuration for the Coordinator's network.

## 1. On the Coordinator: create an enrolment token

```bash
./scripts/create-join-token.sh --out=worker-token.txt
```

- The script writes one **join token** to `worker-token.txt`, mode 600. It holds the single-use enrolment token and the certificate of the Coordinator's NODE authority.
- It prints the Coordinator's fingerprint and the command to run on the worker. It never prints the token.
- The token expires after an hour (`--ttl=SECONDS` sets 60 to 86400 seconds). It can be used once, and the Coordinator keeps only its hash.

Copy the file to the worker, for example with `scp`, and keep it private.

## 2. On the worker: install

```bash
sudo ./scripts/install-node.sh --coordinator=<COORDINATOR> --token-file=worker-token.txt
```

`<COORDINATOR>` is a host name or IP address, or `https://HOST:PORT`. Port 8443 is used when none is given. The installer goes through these steps:

1. It installs the few packages it needs.
2. It builds the NODE daemon from this repository and installs it as `/opt/nettrades/node/nettrades-node`:
   - Go is the exact version `go.mod` names (`GOTOOLCHAIN=auto`);
   - every module is checked against `go.sum` and the Go checksum database.
3. It downloads the ready-made `rpc-server` of the pinned llama.cpp release, checks its SHA-256, and checks that it can use the graphics cards. It stops here if a card can't be used, and says what is missing.
4. It enrols the computer. `nettrades-node enrol` reads the token from standard input, shows the Coordinator's fingerprint, and pins the Coordinator's certificate. The token is not kept. The enrolment and the NODE's private key are stored in `/var/lib/nettrades/node`, which only root can read.
5. It installs and starts the system service `nettrades-node`, in the worker role:
   - each `rpc-server` runs under the `nettrades-rpc` account;
   - it listens on one private address;
   - a firewall rule admits only the Coordinator (#196).
6. It waits until the Coordinator accepts a signed heartbeat, then reports success.

On an empty Ubuntu 24.04 this took 69 seconds.

An older install, the Python agent (`nettrades-spoke.service`), is stopped and removed, together with its configuration.

### Options

| Option | Use |
|---|---|
| `--rpc-host=IP` | The address `rpc-server` listens on. Default: the WireGuard address, or this computer's address on the route to the Coordinator. It must be private. |
| `--rpc-port=PORT` | The first `rpc-server` port (default 50052). Further GPUs use the next ports. |
| `--rpc-allow=IP` | The only address `rpc-server` admits, when the Coordinator connects from an address other than the one in its URL. |
| `--wireguard-config=FILE` | The worker's WireGuard configuration (wg-quick format, mode 600). The connection starts at boot, and `rpc-server` listens on its address ([over the internet](#over-the-internet)). |
| `--wireguard-key` | Show this computer's WireGuard public key, and stop. |
| `--dedicated` | Nobody sits at this computer: it starts [without a desktop](#a-computer-that-only-computes). |
| `--node-name=NAME` | The name shown on the Coordinator (default: the host name). |
| `--build` | Compile `rpc-server` for the cards in this computer ([when](#ready-made-or-compiled)). |
| `--skip-build` | Reuse an `rpc-server` that `--build` made here from the pinned release. |

Running the installer again without `--token-file` updates the worker and keeps its enrolment. To enrol it again:
1. remove the NODE on the Coordinator;
2. delete `/var/lib/nettrades/node/coordinator.json`;
3. run the installer with a new token.

### A computer that only computes

A desktop takes memory of the graphics card, and the worker keeps 1.5 GB of each card back that drives a screen, instead of 0.5 GB. (NVIDIA's driver says which card drives one. For cards of other makers it is 1.5 GB each as long as a monitor is connected to the computer, or was since the worker started, and 0.5 GB without one. On Windows and macOS it stays 1.5 GB.) When nobody sits at the computer, install with `--dedicated`:

- From the next restart on, Linux starts without its desktop (`systemctl set-default multi-user.target`). Nothing is removed, and a session that is open now goes on.
- You can still sign in at the computer in text mode, and with SSH. `sudo systemctl start graphical.target` starts the desktop until the next restart.
- `sudo ./scripts/install-node.sh --uninstall` brings the desktop back, unless you changed the start yourself since then.

It isn't for WSL, where the desktop is that of Windows.

### Over the internet

When the worker and the Coordinator are not on the same private network, they connect with WireGuard. The daemon and Linux (5.6 or later) have it built in: no other program is installed.

1. On the worker: `sudo ./scripts/install-node.sh --wireguard-key`. It shows the public key. The private key is made on this computer and never leaves it.
2. The Coordinator's administrator [adds the worker](wireguard.md#a-node-on-linux-or-a-mac) and gives you a configuration file.
3. On the worker: `chmod 600` the file, then install with `--wireguard-config=FILE`. `--coordinator` is the Coordinator's address inside the private network.

[What the connection does and how to look after it](node-architecture.md#wireguard).

### Ready-made or compiled

The ready-made `rpc-server` uses **Vulkan**, which is part of the drivers for NVIDIA, AMD and Intel cards. The Launcher's NODE uses the same one.

`--build` compiles one with the maker's own toolkit instead: CUDA, ROCm or oneAPI. That takes 10 to 25 minutes, several GB and at least 4 GB of swap. The installer does it by itself where nothing is ready-made:
- on ARM computers;
- for an NVIDIA card in WSL, whose driver has no Vulkan.

When the installer says that an NVIDIA card can't be used, the driver was installed without its graphics part. It names the package to add (`libnvidia-gl-<version>`).

### AMD GPUs that ROCm doesn't list

This is only about `--build`. Some consumer cards, for example RDNA2 (gfx1031), work only with `HSA_OVERRIDE_GFX_VERSION` set. The installer sets it in the service when every AMD GPU found needs the same value. When they need different values, it warns you and sets none.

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

## The parts of a model that a worker keeps

When a worker leaves a cluster or comes back, the engine starts again and gives every worker its part of the model. A worker keeps the parts that it got in `/var/lib/nettrades/rpc-cache`. The next time the Coordinator sends only a checksum for each, and the worker reads the part from its own disk.

- **What is kept:** parts over 10 MB. That is 85 % of a 12B model (7 GB), and little of a very small one.
- **How much:** twice the memory of the worker's cards, and 10 GB of the disk always stay free. What no model used for 30 days is deleted, then what wasn't used longest. On a disk without room for one model that fills the cards nothing is kept, and the log says so.
- **Only whole parts are used.** `rpc-server` itself doesn't check them. So the daemon reads every new part and compares its checksum, before `rpc-server` starts and while it runs. After a power cut or a full disk, what is damaged is deleted and sent again.
- **To turn it off:** add `--rpc-cache=false` to `ExecStart` in `/etc/systemd/system/nettrades-node.service`, then run `systemctl daemon-reload` and restart the service.

`nettrades-node/internal/worker/cache.go` explains how it works.

## A computer with little memory of its own

Each `rpc-server` also takes memory of the computer (RAM) for the driver of its card: about 1 GB for a compiled one, and we count half of that for the ready-made one. When there is too little for all cards, those with the least memory do nothing. The log names them, and so does `worker_cards_left` in `/health`. A computer with 8 GB uses up to eight cards with the ready-made `rpc-server`, and up to four with a compiled one.

## Not yet covered

- **Computers without a graphics card:** they can run `rpc-server` on the processor, but a cluster doesn't use them yet.
- **Discovery:** a worker can't find its Coordinator by DNS or mDNS yet (ADR-048 decision 1). It is given the address.
- **WireGuard without a file:** the administrator still passes the configuration on by hand.
- **Number of `rpc-server` processes:** there is one per GPU, if there is [memory for it](#a-computer-with-little-memory-of-its-own). To use fewer GPUs, hide the others in the service with `GGML_VK_VISIBLE_DEVICES`, or for a compiled `rpc-server` with `CUDA_VISIBLE_DEVICES` or `HIP_VISIBLE_DEVICES`.
