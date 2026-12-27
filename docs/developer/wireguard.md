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

## A NODE on Linux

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

A NODE refuses a file that sends all its traffic through the connection.

## How it works

The Coordinator runs in a container that can't change the server's network.
`scripts/wireguard-console.py` runs on the server, seconds after its start and then once a minute
(`nettrades-wireguard-console.timer`). It tells the Coordinator which devices `wg0` has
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
restarts.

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
