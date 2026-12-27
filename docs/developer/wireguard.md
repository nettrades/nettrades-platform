# WireGuard Documentation

## 1. Introduction

There are two WireGuard VPNs used in the NETTRADES platform:

* 'Admin VPN' – for secure administrative SSH access.

* 'Internal WireGuard' – for encrypted communication between platform microservices.

---

## 2. Overview


| VPN | Port | Subnet |Purpose |Who Uses It |
|--------|---------|--------------|--------------|--------------|
| `Admin VPN` | 51821 | 10.10.10.0/24 | Secure SSH access for administrators| Secure SSH access for administrators|
| `Internal WireGuard` | 51820 | 10.0.0.0/16 | Service-to-service encryption | Microservices (LangGraph, NVIDIA dynamo, etc.) |

The two VPNs are isolated – the admin VPN cannot reach the internal WireGuard subnet (10.0.0.0/16) thanks to iptables rules applied during deployment.

## 3. Admin VPN (For Administrators)

### Creation

The Admin VPN is **not** part of the Docker Compose stack. It is created **directly on the host system** by the `phase-system.sh` script during Phase 0.

**Script**: `scripts/phase-system.sh` (section 10)

**What it does**:

1. Creates the directory `/etc/wireguard/admin/`.
2. Generates WireGuard keys (`privatekey` and `publickey`).
3. Creates a configuration file `wg0.conf` with:

```ini

   [Interface]
   PrivateKey = <private-key>
   ListenPort = 51821
   
```

4. Brings up the wg0 interface:

```bash

sudo ip link add wg0 type wireguard
sudo wg setconf wg0 /etc/wireguard/admin/wg0.conf
sudo ip addr add 10.10.10.1/24 dev wg0
sudo ip link set wg0 up   

```
5. Installs a management script (wireguard-manager.sh) to add/remove VPN peers.

6. Configures the firewall (UFW/iptables) to allow UDP port 51821.


### How It Works


* The server runs a WireGuard server on port 51821 with subnet 10.10.10.0/24.

* Each administrator gets a unique IP (e.g., 10.10.10.2, 10.10.10.3, …).

* Administrators install a WireGuard client on their device, import a .conf file, and connect.

* Once connected, they can SSH to the server using the server’s VPN IP (10.10.10.1).

Some of this is automated now.

### Generating a Client Configuration

On the server, run the script (created during deployment):
```bash
/usr/local/bin/add-wireguard-user.sh <username>
```
(A copy of it is in the scripts folder)

Example:
```bash

/usr/local/bin/add-wireguard-user.sh alice
```

This will:

* Generate a new private/public key pair for the user.

* Assign the next available IP in the 10.10.10.0/24 range.

* Add the user’s public key to the server’s WireGuard configuration.

* Create a .conf file at /root/wireguard-clients/alice.conf.

Send this .conf file to the user securely (e.g., encrypted email, shared via a secure channel).



### Managing peers through the Coordinator API

The Coordinator keeps the Admin VPN's peers in `nettrades_infra`
(`nettrades_wireguard_peer`, migration 0015). A peer is a person's device or a
NODE. Its address comes from `NETTRADES_WG_SUBNET`, which should equal the
Admin VPN subnet above. Every add and revoke is recorded with the name of
who made it.

The device makes its own key pair, and only its public key is sent. The
Coordinator never has, stores or returns a private key.

```bash
# On the device: make the key pair. The private key never leaves it.
wg genkey | tee privatekey | wg pubkey > publickey

# An administrator or operator adds the peer (signed in, or the service key).
curl -sS -X POST https://coordinator.example/api/wireguard/users \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "Alice laptop", "principal_id": "prn_...", "public_key": "'"$(cat publickey)"'"}'
```

The answer has the peer's address and the interface's public key and
endpoint (`NETTRADES_WG_SERVER_PUBLIC_KEY`, `NETTRADES_WG_ENDPOINT`). The
device puts them in its own `.conf`, beside its private key.

| Route | Who | What |
|---|---|---|
| `GET /api/wireguard/status` | admin, operator, auditor | subnet, server address, public key, endpoint, number of peers |
| `GET /api/wireguard/users` | admin, operator, auditor | the peers; `?include_revoked=true` adds revoked ones |
| `POST /api/wireguard/users` | admin, operator | add a peer: `name`, `public_key`, `principal_id` or `node_key`, optional `allowed_ips` |
| `DELETE /api/wireguard/users/{peer_id}` | admin, operator | revoke a peer; revoking twice changes nothing |
| `GET /api/wireguard/peers.conf` | admin, operator | the `[Peer]` sections of every active peer |

The rules for `allowed_ips`:

- they are private networks only;
- the peer's own `/32` is always included;
- they may not overlap another peer's networks or the interface's address.

Application keys cannot use these routes.

The API never changes the host. The host side applies the peers with its own
rights:

```bash
curl -sS -H "X-API-Key: $LANGGRAPH_API_KEY" \
  https://coordinator.example/api/wireguard/peers.conf > /etc/wireguard/admin/peers.conf
wg syncconf wg0 <(cat /etc/wireguard/admin/wg0.conf /etc/wireguard/admin/peers.conf)
```

### A NODE on Linux

The NODE has WireGuard built in ([details](node-architecture.md#wireguard)); `wg` isn't needed.

1. On the NODE, `sudo nettrades-node wireguard key` makes its key and shows the public half. A GPU worker that isn't installed yet uses `sudo ./scripts/install-node.sh --wireguard-key`.
2. An administrator adds that key with `POST /api/wireguard/users`, and applies the peers as above. The answer has what the file below needs.
3. The file for the NODE, without a private key:

    ```ini
    [Interface]
    Address = 10.10.10.7/32            # the peer's address from the answer

    [Peer]
    PublicKey = <the interface's public key>
    Endpoint = coordinator.example:51821
    AllowedIPs = 10.10.10.0/24         # the Coordinator's private network only
    ```

4. On the NODE: `chmod 600 node.conf`, then `sudo nettrades-node wireguard install --config-file node.conf`.

The files that `add-wireguard-user.sh` makes are for people's devices: they send all traffic through the connection, which a NODE refuses.

### Connecting from a Client

#### Windows / macOS

* Download and install WireGuard.

* Open WireGuard -> Import tunnel(s) from file.

* Select the .conf file.

* Click Activate.

#### Linux

```bash

sudo wg-quick up ./alice.conf

```

#### Android / iOS

* Install the WireGuard app.

* Add a new tunnel -> Import from file or scan a QR code (you can generate a QR code from the .conf file using qrencode -t ansiutf8 < alice.conf).

### SSH Access

Once connected to the VPN, SSH to the server:

```bash

ssh root@10.10.10.1
# or
ssh ubuntu@10.10.10.1
```

Password authentication is allowed from the VPN subnet (10.10.10.0/24).


#### Internal WireGuard (For Microservices)

##### Creation

The Internal WireGuard is defined as a Docker container in the docker-compose.yaml file. It is fully automated and does not require administrator interaction.

Service name: wireguard-internal

Container name: wireguard-internal

Configuration:

```yaml

wireguard-internal:
  image: linuxserver/wireguard
  container_name: wireguard-internal
  cap_add:
    - NET_ADMIN
  environment:
    - PUID=1000
    - PGID=1000
    - TZ=UTC
    - SERVERURL=${DOMAIN}
    - SERVERPORT=${WG_INTERNAL_PORT:-51820}
    - PEERS=1
    - PEERDNS=8.8.8.8
    - INTERNAL_SUBNET=${WG_INTERNAL_SUBNET:-10.0.0.0/16}
  volumes:
    - /etc/wireguard-internal:/config
    - /lib/modules:/lib/modules:ro
  ports:
    - "${WG_INTERNAL_PORT:-51820}:${WG_INTERNAL_PORT:-51820}/udp"
  sysctls:
    - net.ipv4.conf.all.src_valid_mark=1
    - net.ipv4.ip_forward=1
  restart: unless-stopped

```

##### Key points:

* Uses a separate port (51820) from the Admin VPN.

* Uses a different subnet (10.0.0.0/16) to avoid routing conflicts.

* The container stores its configuration in /etc/wireguard-internal (isolated from the host's Admin VPN config).

* Keys are automatically generated by the container on first start.

* No human intervention is required; it is set up during the Docker Compose deployment.


#### Purpose

* Ensures encrypted communication between platform components (LangGraph, NVIDIA Dynamo, PostgreSQL, etc.).

* Used in the hub-and-spoke architecture and the GPU marketplace to secure traffic between nodes.



#### Configuration File (Kubernetes / GPU Marketplace)

When deploying the GPU marketplace on Kubernetes, the ConfigMap wireguard-peers (in namespace NVIDIAdynamo) defines the WireGuard configuration. Example:

```yaml

apiVersion: v1
kind: ConfigMap
metadata:
  name: wireguard-peers
  namespace: NVIDIAdynamo
data:
  wg0.conf: |
    [Interface]
    Address = 10.100.0.1/24
    ListenPort = 51820
    PrivateKey = ${WG_PRIVATE_KEY}   # injected from Secret
    [Peer]
    PublicKey = ${PEER1_PUBLIC_KEY}
    AllowedIPs = 10.100.0.2/32
    PersistentKeepalive = 25
```

* The subnet `10.100.0.0/24` is used for the GPU marketplace.

* This subnet is `outside` the `10.0.0.0/16` range, so it is `not blocked` by the admin VPN isolation rules.

* The actual keys are stored in a Kubernetes `Secret` (not in the ConfigMap) to keep them secure.

No User Action Required

Administrators do not need to interact with the internal WireGuard. It is set up during deployment and runs automatically.




#### Security Isolation

To prevent administrators from accidentally (or maliciously) accessing internal services over the VPN, an iptables rule is applied in phase-system.sh:

```bash

iptables -I FORWARD -i wg0 -d 10.0.0.0/16 -j DROP

```

This rule blocks traffic from the Admin VPN interface (wg0) to the internal WireGuard subnet (10.0.0.0/16). Administrators can only reach the host itself via SSH, not the internal microservices.

#### Ports and Firewall

| Port | Protocol | Purpose |
|---------|-----------|-----------|
| 51820 | UDP | Internal WireGuard |
| 51821 | UDP | Admin VPN |
| 22 | TCP | SSH (main) – key-only |


UFW is configured to allow these ports. If you lose your SSH key, connect the admin VPN: port 22 accepts password sign-in only from the admin network (10.10.10.0/24) and the server's own private LAN. On a cloud server that LAN is the VPC subnet, which other machines may share: set `NETTRADES_SSH_LAN_PASSWORDS=off` when running Phase 0 to allow passwords from the admin VPN only. Earlier versions also ran a rescue SSH server on port 2222; Phase 0 removes it.

#### Key Management

* Admin VPN: Each user has their own key pair; keys can be revoked by removing the peer from the server config.

* Internal WireGuard: Keys are managed automatically by the container and stored in /etc/wireguard-internal; administrators do not need to handle them.

###  Troubleshooting

#### Admin VPN not starting

Check the service status:

```bash

systemctl status wg-quick@admin-wg0

```

If it fails, ensure WireGuard tools are installed:

```bash

apt install -y --no-install-recommends wireguard-tools iptables

```

Then restart:

```bash

systemctl restart wg-quick@admin-wg0

```

#### Cannot SSH via VPN

* Ensure you are connected to the VPN (wg show should show a handshake).

* Try SSH to 10.10.10.1 with a password.

* Check that the SSH server allows password auth from 10.10.10.0/24 (it should, as configured in sshd_config).


#### Internal WireGuard container fails to start

Check the Docker logs:

```bash

docker logs wireguard-internal

```

Ensure that port 51820 is not already in use on the host.


#### Revoking a user (Admin VPN)

Remove the user’s [Peer] block from /etc/wireguard/admin/wg0.conf, then reload:

```bash

wg syncconf wg0 <(wg-quick strip wg0)

```

### Useful Commands

| Command | Description |
|--------|---------|
| `wg show` | Show current WireGuard connections |
| `wg genkey` | Generate a new private key |
| `wg genpsk` | Generate a pre-shared key |
| `systemctl status wg-quick@admin-wg0` | Check admin VPN status |
| `cat /root/wireguard-clients/*.conf` | List all generated client configs |
| `docker logs wireguard-internal` | List all generated client configs |


### References

[WireGuard Official Site](https://www.wireguard.com/)

[NETTRADES Platform Documentation](https://github.com/nettrades/nettrades-platform/tree/main/docs)

