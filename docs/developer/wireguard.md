# WireGuard

[WireGuard](https://www.wireguard.com/) is the encrypted way to the Coordinator's
server over the internet: for the devices of administrators, and for NODEs and GPU
workers outside your building. On one local network it isn't needed.

| | |
|---|---|
| Interface on the server | `wg0`, UDP port 51821 |
| Network | `10.10.10.0/24`; the server is `10.10.10.1` |
| Settings on the server | `/etc/wireguard/admin/wg0.conf` (only root reads it) |
| Devices and NODEs | in the Coordinator's database |

NODEs and GPU workers can have [a network of their own](#a-network-of-their-own-for-nodes-and-gpu-workers). It is off at first.

Phase 0 of the installation makes the interface and opens the port. In front of a
router or a cloud firewall, let UDP 51821 through to the server.

## On the screen

**Private network** in the admin console, or in the Launcher under **Organisation**:

- **Add a device:** a name, the person or the NODE that uses it, and its key. The
  page makes the key in the browser window, or takes the public key of a device that has one.
- The **settings for the device** are shown once, to save as a file or to copy.
  They hold its private key when the page made one. The Coordinator gets only the public key,
  so nobody can show them again: add the device again with a new key instead.
- **Last contact** says when the server heard from each device.
- **Remove** asks first. The device can't connect any more within a minute. The
  connections of the others go on.

Administrators and operators can change it, auditors see it. Who added and removed a
device is in the [record of changes](changes-and-audit.md). When a person's account is
deleted, their devices are removed too.

On the device, install the WireGuard app (Windows, macOS, Android, iOS) and import the
file, or on Linux run `sudo wg-quick up ./nettrades.conf`. Only the private network goes
through the connection, not everything that the device sends. Then, for example,
`ssh ubuntu@10.10.10.1` reaches the server.

Password sign-in over SSH works only from this network and from the server's own local
network. On a cloud server that local network may be shared with others: set
`NETTRADES_SSH_LAN_PASSWORDS=off` when you run Phase 0 to allow passwords only here.

## A NODE on Linux or a Mac

The NODE has WireGuard built in ([details](node-architecture.md#wireguard)); `wg` isn't needed.

1. On the NODE, `sudo nettrades-node wireguard key` makes its key and shows the public half. A GPU worker that isn't installed yet uses `sudo ./scripts/install-node.sh --wireguard-key`.
2. An administrator adds it on the page, with **The device has a key already**. A computer that hasn't joined yet isn't in the list, so choose the person who looks after it. The page gives the file for the NODE:

    ```ini
    [Interface]
    # PrivateKey: it stays on the device
    Address = 10.10.10.7/32

    [Peer]
    PublicKey = <the server's public key>
    Endpoint = coordinator.example:51821
    AllowedIPs = 10.10.10.0/24
    PersistentKeepalive = 25
    ```

3. On the NODE: `chmod 600 nettrades.conf`, then `sudo nettrades-node wireguard install --config-file nettrades.conf`.

On a Mac the program is in `~/Library/Application Support/NETTRADES/node/bin` once the NODE is installed as a service. Write its whole path, in quotation marks, instead of `nettrades-node`.

A NODE refuses a file that sends all its traffic through the connection.

## A network of their own for NODEs and GPU workers

An administrator switches it on under **Private network** (setting `wireguard.computers`). The server
makes it within a minute. From then on a NODE that is added comes into it, and not into the
network of the people who administer the server.

| | People's devices | NODEs and GPU workers |
|---|---|---|
| Interface on the server | `wg0` | `wg-nodes` |
| UDP port | 51821 | 51820 |
| Network | `10.10.10.0/24` | `10.100.0.0/16`, or `NETTRADES_WG_NODES_SUBNET` |
| Passwords over SSH | yes | no |
| At first | on | off |

- **For a computer that hasn't joined yet**, choose the person who looks after it and tick **It is a NODE or a GPU worker**.
- **NODEs from before** stay in the network where they are. Remove one and add it again to move it.
- **Switched off**, the interface goes, and its computers can't connect. They keep their addresses and connect again when it is switched on, without new settings.
- **Choose another subnet before the first computer is added.** It must not overlap the first network.

### When to switch it on

| Where the computers are | |
|---|---|
| On the Coordinator's own server | Not needed. The services are on one computer, and Docker's networks say who can reach whom. |
| In a network of your own | Usually not needed. A NODE's messages to the Coordinator are encrypted already. |
| In a network that others use too | Switch it on when GPU workers share a model: what they exchange with the Coordinator isn't encrypted otherwise. |
| Over the internet | Switch it on. A GPU worker is reached only over a private network. |

### What it costs

Measured between two network namespaces on one computer, a virtual machine, so without a cable in between and with more
overhead than on a server:

| | Plain | WireGuard |
|---|---|---|
| 200 bytes there and back | 0.08 ms | 0.29 ms |
| 200 bytes there, 20 KB back | 0.08 ms | 0.59 ms |
| 20 KB there and back | 0.08 ms | 0.86 ms |
| Most data in a second | 23 Gbit | 0.5 Gbit |

A question to a NODE takes seconds, so nobody notices half a millisecond. A model that is split over several workers
exchanges data for each word: at 65 tokens a second, 0.8 ms are about 5 %. Loading a large model onto a worker over the
network takes the longest. A server with a fast processor does several Gbit a second; measure yours with `iperf3`.

## How it works

The Coordinator runs in a container that can't change the server's network.
`scripts/wireguard-console.py` runs on the server, seconds after its start and then once a minute
(`nettrades-wireguard-console.timer`). It tells the Coordinator which devices `wg0` and `wg-nodes` have
and gets the list of those that belong there. Then it changes only what is different.

- It runs as the deploy user, with the one right to change the network. systemd hands it
  the file with the server's private key, which is in no report.
- After a restart of the server it makes `wg0` again from that file, with the devices of
  its own copy of the list, before the Coordinator answers.
- A device that somebody added on the server with `wg` or in `wg0.conf` stays. The page
  says how many there are. The Coordinator doesn't give their addresses to others.
- It needs systemd and a kernel with WireGuard (Linux 5.6 or later).

To turn it off, run `sudo systemctl disable --now nettrades-wireguard-console.timer`.
To see what the server reports, run `sudo ./scripts/wireguard-console.py --show`.

`scripts/testing/wireguard-tunnels.sh` tries it with real tunnels, in a container that is gone
afterwards: one of two devices is removed while the other stays connected, and the server
restarts. It also switches the network for computers on, off and on again.

The network can be another one: put `Address = 10.20.0.1/16` into `wg0.conf` before the
first device is added, and start the server again. The Coordinator then gives addresses of
that network, from a /16 (65,000 devices) to a /30.
[Variables](environment-variables.md) can set the same.

### On the command line

`scripts/wireguard-manager.sh` keeps devices of its own in `/etc/wireguard`, apart from the
Coordinator's. Use one or the other. Its `list` and `status` only read.

## Routes

A device makes its own key pair, and only its public key is sent. No route takes or
returns a private key.

```bash
curl -sS -X POST https://coordinator.example/api/wireguard/users \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "Laptop", "principal_id": "prn_...", "public_key": "'"$(cat publickey)"'"}'
```

| Route | Who | What |
|---|---|---|
| `GET /api/wireguard/screen` | admin, operator, auditor | what the page shows: the newest 200 devices with their last contact; `?q=` looks for a name, a person or an address |
| `GET /api/wireguard/owners` | admin, operator | people and NODEs that a new device can be for, by `?q=` |
| `GET /api/wireguard/status` | admin, operator, auditor | subnet, server address, public key, endpoint, number of peers |
| `GET /api/wireguard/users` | admin, operator, auditor | the peers; `?include_revoked=true` adds revoked ones |
| `POST /api/wireguard/users` | admin, operator | add a peer: `name`, `public_key`, `principal_id` or `node_key`, optional `allowed_ips` |
| `DELETE /api/wireguard/users/{peer_id}` | admin, operator | revoke a peer; revoking twice changes nothing |
| `GET /api/wireguard/peers.conf` | admin, operator | the `[Peer]` sections of every active peer |

The rules for `allowed_ips`:

- they are private networks only;
- the peer's own `/32` is always included;
- they may not overlap another peer's networks or the interface's address.

A network behind a device also needs a route on the server, which you add yourself.
Application keys cannot use these routes.

## When it doesn't work

| What you see | What to do |
|---|---|
| The page says that the server hasn't said anything | `systemctl status nettrades-wireguard-console.timer` and `journalctl -u nettrades-wireguard-console` on the server |
| "Never connected yet" | UDP port 51821 must reach the server: look at the router and the cloud firewall. The address in the settings must be the one from outside |
| A device was connected before a restart of the server | It connects again by itself within about 20 seconds |
| What the interface has now | `sudo wg show wg0` |
