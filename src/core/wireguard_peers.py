# =============================================================================
# FILE: src/core/wireguard_peers.py
# PURPOSE:
#   The Coordinator's WireGuard peers, in nettrades_infra (issue #265,
#   ADR-043 decision 1; migration 0015). Odoo is not involved.
#
#   A peer is a person's device (principal_id) or a NODE (node_key) on the
#   Coordinator's WireGuard interface:
#     - The device makes its own key pair and sends only the public key. The
#       Coordinator never has, stores or returns a private key.
#     - add_peer() gives it the lowest free address in NETTRADES_WG_SUBNET
#       (default 10.10.10.0/24), skipping the network address, the broadcast
#       address and the interface's own address (NETTRADES_WG_SERVER_ADDRESS,
#       default the subnet's first address). It runs under a transaction-level
#       advisory lock, so two adds at once never get the same address; the
#       unique index on active addresses would refuse it anyway.
#     - revoke_peer() is idempotent; a revoked peer's address can be given
#       to a new peer.
#     - render_peers() is the [Peer] sections for the interface, one per peer
#       that is not revoked, for whoever applies them by hand
#       (GET /api/wireguard/peers.conf).
#     - exchange() is the visit of scripts/wireguard-console.py (#626): the API
#       process never changes the host. That program runs on the server, brings
#       what the interface has once a minute (nettrades_wireguard_server,
#       migration 0052), and gets the peers that belong there. screen() is what
#       the administrator's page shows of both.
#   Every change writes one row to nettrades_wireguard_change in the same
#   transaction.
#
#   THE NETWORK FOR COMPUTERS. NODEs and GPU workers can have a network of their
#   own, apart from the devices of the people who administer the server. It is a
#   second interface there (wg-nodes), and only there while the setting
#   wireguard.computers is on. A peer belongs to it by its address, which is in
#   NETTRADES_WG_NODES_SUBNET (default 10.100.0.0/16). Off, these peers keep
#   their addresses and can't connect; on again, they connect as before.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import logging
import os
import re
from typing import Any, Optional
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import server_orders
import settings
import tenancy
from identity import people

_logger = logging.getLogger(__name__)

DEFAULT_SUBNET = "10.10.10.0/24"
COMPUTERS_SUBNET = "10.100.0.0/16"
COMPUTERS_PORT = 51820  # as in scripts/wireguard-console.py
COMPUTERS_ON = "wireguard.computers"  # the setting
NETWORKS = ("people", "computers")
MAX_ALLOWED_IPS = 16
_LOCK = "nettrades_wireguard_peer.address"
# A WireGuard key: 32 bytes in base64. The last character before "=" can
# only be one of these, because 32 bytes leave its low two bits unused.
_KEY = re.compile(r"^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$")
SHOWN = 200  # peers on one page of the screen
SILENT_AFTER = dt.timedelta(minutes=5)
# About 30,000 peers.
MAX_REPORT = 4 * 1024 * 1024
_NODE_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,200}$")


class PeerError(Exception):
    """Base class; the message is safe to show."""


class Invalid(PeerError):
    """A value is not valid (422)."""


class NotFound(PeerError):
    """No such peer, principal or NODE (404)."""


class Conflict(PeerError):
    """The public key is already in use, or the subnet is full (409)."""


# -----------------------------------------------------------------------------
# The subnet
# -----------------------------------------------------------------------------
def _interface(report: Optional[dict]) -> dict:
    return (report or {}).get("interface") or {}


def subnet(report: Optional[dict] = None) -> ipaddress.IPv4Network:
    """NETTRADES_WG_SUBNET, or the network that the interface is in: an IPv4
    network from /16 to /30."""
    said = "NETTRADES_WG_SUBNET"
    raw = os.environ.get(said, "").strip()
    if not raw and _interface(report).get("address"):
        said = "the network of the interface on the server"
        raw = str(ipaddress.ip_interface(_interface(report)["address"]).network)
    return _network(raw or DEFAULT_SUBNET, said)


def _network(raw: str, said: str) -> ipaddress.IPv4Network:
    try:
        net = ipaddress.ip_network(raw, strict=True)
    except ValueError:
        raise Invalid(f"{said} is not a network: {raw!r}") from None
    if net.version != 4 or not 16 <= net.prefixlen <= 30 or not net.is_private:
        raise Invalid(f"{said} must be a private IPv4 network, /16 to /30")
    return net


def computers_subnet(report: Optional[dict] = None) -> ipaddress.IPv4Network:
    """The network for computers. The server has its first address."""
    said = "NETTRADES_WG_NODES_SUBNET"
    net = _network(os.environ.get(said, "").strip() or COMPUTERS_SUBNET, said)
    people = subnet(report)
    if net.overlaps(people):
        raise Invalid(f"{said} overlaps the network of the people's devices, {people}")
    return net


def server_address(
    net: ipaddress.IPv4Network, report: Optional[dict] = None
) -> ipaddress.IPv4Address:
    """NETTRADES_WG_SERVER_ADDRESS, or what the interface has, or the subnet's
    first address."""
    raw = os.environ.get("NETTRADES_WG_SERVER_ADDRESS", "").strip()
    if not raw:
        there = _interface(report).get("address")
        if there and ipaddress.ip_interface(there).ip in net:
            return ipaddress.ip_interface(there).ip
        return net.network_address + 1
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        raise Invalid("NETTRADES_WG_SERVER_ADDRESS is not an address") from None
    if addr not in net:
        raise Invalid("NETTRADES_WG_SERVER_ADDRESS is outside NETTRADES_WG_SUBNET")
    return addr


def free_address(net, server, used) -> ipaddress.IPv4Address:
    """The lowest host address in net that is not the server's or used."""
    taken = set(used) | {server}
    for host in net.hosts():
        if host not in taken:
            return host
    raise Conflict(f"no free address left in {net}")


# -----------------------------------------------------------------------------
# Checks
# -----------------------------------------------------------------------------
def _name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 100:
        raise Invalid("the name must be text of 1 to 100 characters")
    if any(c in value for c in "\r\n\0"):
        raise Invalid("the name must be one line")
    return value.strip()


def _public_key(value: Any) -> str:
    if not isinstance(value, str) or not _KEY.match(value):
        raise Invalid(
            "public_key must be a WireGuard public key (44 characters of base64)"
        )
    return value


def _allowed_ips(value: Any, address) -> list[str]:
    own = f"{address}/32"
    if value is None:
        return [own]
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ALLOWED_IPS:
        raise Invalid(f"allowed_ips must be a list of 1 to {MAX_ALLOWED_IPS} networks")
    out = []
    for v in value:
        try:
            net = ipaddress.ip_network(v, strict=True)
        except (ValueError, TypeError):
            raise Invalid(f"allowed_ips: {v!r} is not a network") from None
        if not net.is_private or net.prefixlen == 0:
            # Only private ranges: a peer never becomes a route to the internet.
            raise Invalid(f"allowed_ips: {v} must be a private network")
        out.append(str(net))
    if own not in out:
        out.insert(0, own)
    return out[:MAX_ALLOWED_IPS]


def check_no_overlap(new_ips, taken_ips, server) -> None:
    """WireGuard sends each address to exactly one peer, so a peer whose
    networks overlap another peer's, or the interface's own address, would
    take that traffic. Refuse it."""
    taken = [ipaddress.ip_network(n) for n in taken_ips]
    taken.append(ipaddress.ip_network(f"{server}/32"))
    for n in new_ips:
        net = ipaddress.ip_network(n)
        for t in taken:
            if net.version == t.version and net.overlaps(t):
                raise Conflict(f"allowed_ips: {net} overlaps {t}, already routed")


# -----------------------------------------------------------------------------
# Records
# -----------------------------------------------------------------------------
_COLUMNS = (
    "peer_id, principal_id, node_key, name, public_key, host(address) AS address,"
    " allowed_ips::text[] AS allowed_ips, created_by, created_at, revoked_at,"
    " revoked_by"
)


def public(row: dict) -> dict:
    out = {
        k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in row.items()
    }
    out["revoked"] = row.get("revoked_at") is not None
    return out


async def _record(cur, peer_id: str, action: str, detail: dict, changed_by: str):
    await cur.execute(
        "INSERT INTO nettrades_wireguard_change (peer_id, action, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (peer_id, action, json.dumps(detail), changed_by),
    )


async def add_peer(
    pool,
    *,
    name: Any,
    public_key: Any,
    principal_id: Optional[str] = None,
    node_key: Optional[str] = None,
    allowed_ips: Any = None,
    network: Optional[str] = None,
    changed_by: str,
) -> dict:
    """Add a peer for one principal or one NODE, with the next free address.
    network: "people" or "computers"; None: a NODE goes into the network for
    computers when there is one, everybody else into the people's."""
    name = _name(name)
    public_key = _public_key(public_key)
    if (principal_id is None) == (node_key is None):
        raise Invalid("name exactly one of principal_id and node_key")
    if principal_id is not None:
        principal_id = tenancy._check_id(principal_id, "prn", "principal_id")
    if node_key is not None and (
        not isinstance(node_key, str) or not _NODE_KEY.match(node_key)
    ):
        raise Invalid("node_key is not a NODE key")
    peer_id = tenancy.new_id("wgp")
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        "SELECT pg_advisory_xact_lock(hashtext(%s))", (_LOCK,)
                    )
                    await cur.execute(
                        "SELECT host(address) AS a, allowed_ips::text[] AS ips"
                        " FROM nettrades_wireguard_peer WHERE revoked_at IS NULL"
                    )
                    active = await cur.fetchall()
                    await cur.execute("SELECT report FROM nettrades_wireguard_server")
                    report = (await cur.fetchone())["report"]
                    on = await settings.value_on(conn, COMPUTERS_ON) == 1
                    if network is None:
                        network = NETWORKS[on and node_key is not None]
                    if network not in NETWORKS:
                        raise Invalid(f"network is one of {', '.join(NETWORKS)}")
                    net, server = subnet(report), None
                    if network == "computers":
                        if not on:
                            raise Conflict("the network for computers is switched off")
                        if not _interface(_second(report)):
                            raise Conflict(
                                "the server is still making the network for"
                                " computers: try again in a minute"
                            )
                        other, net = net, computers_subnet(report)
                        server = net.network_address + 1
                    else:
                        other = computers_subnet(report) if on else None
                        server = server_address(net, report)
                    by_hand = await _by_hand(cur, report)
                    used = {ipaddress.ip_address(r["a"]) for r in active}
                    used |= _hosts(by_hand, net)
                    address = free_address(net, server, used)
                    ips = _allowed_ips(allowed_ips, address)
                    taken = [n for r in active for n in r["ips"]]
                    if other:
                        taken.append(str(other))
                    check_no_overlap(ips, [*taken, *by_hand], server)
                    await cur.execute(
                        "INSERT INTO nettrades_wireguard_peer (peer_id, principal_id,"
                        " node_key, name, public_key, address, allowed_ips, created_by)"
                        " VALUES (%s, %s, %s, %s, %s, %s, %s::cidr[], %s)"
                        f" RETURNING {_COLUMNS}",
                        (
                            peer_id,
                            principal_id,
                            node_key,
                            name,
                            public_key,
                            f"{address}/32",
                            ips,
                            changed_by,
                        ),
                    )
                    row = await cur.fetchone()
                    await _record(
                        cur,
                        peer_id,
                        "add",
                        {
                            "name": name,
                            "principal_id": principal_id,
                            "node_key": node_key,
                            "address": str(address),
                            "allowed_ips": ips,
                        },
                        changed_by,
                    )
    except psycopg.errors.UniqueViolation:
        raise Conflict("that public key already has a peer") from None
    except psycopg.errors.ForeignKeyViolation:
        raise NotFound("no such principal or NODE") from None
    _logger.info(
        "WireGuard peer %s (%s) added by %s", peer_id, row["address"], changed_by
    )
    return row


async def list_peers(pool, *, include_revoked: bool = False) -> list[dict]:
    where = "" if include_revoked else " WHERE revoked_at IS NULL"
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"SELECT {_COLUMNS} FROM nettrades_wireguard_peer{where}"
                " ORDER BY address, created_at"
            )
            return await cur.fetchall()


async def revoke_in(cur, peer_id: str, *, changed_by: str) -> None:
    """Revoke the peer in the caller's transaction."""
    await cur.execute(
        "UPDATE nettrades_wireguard_peer SET revoked_at = now(), revoked_by = %s"
        " WHERE peer_id = %s AND revoked_at IS NULL RETURNING peer_id",
        (changed_by, peer_id),
    )
    if await cur.fetchone() is not None:
        await _record(cur, peer_id, "revoke", {}, changed_by)
        _logger.warning("WireGuard peer %s revoked by %s", peer_id, changed_by)


async def revoke_peer(pool, peer_id: str, *, changed_by: str) -> dict:
    """Revoke the peer. Revoking it again changes and records nothing."""
    peer_id = tenancy._check_id(peer_id, "wgp", "peer_id")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await revoke_in(cur, peer_id, changed_by=changed_by)
                await cur.execute(
                    f"SELECT {_COLUMNS} FROM nettrades_wireguard_peer WHERE peer_id = %s",
                    (peer_id,),
                )
                row = await cur.fetchone()
    if row is None:
        raise NotFound(f"no WireGuard peer {peer_id}")
    return row


async def render_peers(pool, network: str = "people") -> str:
    """The [Peer] sections of every peer of a network that is not revoked, for
    the interface's configuration. Names are left out: they are labels for
    people, not for the interface."""
    computers = computers_subnet(await last_report(pool))
    lines = [
        "# NETTRADES WireGuard peers, from nettrades_infra.",
        "# Generated: do not edit; add and revoke peers through the Coordinator.",
    ]
    for p in await list_peers(pool):
        inside = ipaddress.ip_address(p["address"]) in computers
        if inside != (network == "computers"):
            continue
        lines += [
            "",
            f"# {p['peer_id']}",
            "[Peer]",
            f"PublicKey = {p['public_key']}",
            f"AllowedIPs = {', '.join(p['allowed_ips'])}",
        ]
    return "\n".join(lines) + "\n"


def server_info(report: Optional[dict] = None) -> dict:
    """What a device needs to set up its side, all public: the interface's
    public key and endpoint, the subnet and its address. What isn't configured
    comes from the interface; the endpoint's name is then the one that people
    open in a browser."""
    net, there = subnet(report), _interface(report)
    endpoint = os.environ.get("NETTRADES_WG_ENDPOINT", "").strip()
    host = urlsplit(os.environ.get("NETTRADES_WEB_URL", "")).hostname
    if not endpoint and host and there:
        endpoint = f"{f'[{host}]' if ':' in host else host}:{there['port']}"
    return {
        "subnet": str(net),
        "server_address": str(server_address(net, report)),
        "server_public_key": os.environ.get(
            "NETTRADES_WG_SERVER_PUBLIC_KEY", ""
        ).strip()
        or there.get("public_key"),
        "endpoint": endpoint or None,
    }


def computers_info(report: Optional[dict] = None) -> dict:
    """The same for the network for computers. The server makes its key, so
    there is none before its first visit."""
    net = computers_subnet(report)
    host = urlsplit(f"//{server_info(report)['endpoint'] or ''}").hostname
    if host and ":" in host:
        host = f"[{host}]"
    return {
        "subnet": str(net),
        "server_address": str(net.network_address + 1),
        "server_public_key": _interface(_second(report)).get("public_key"),
        "endpoint": f"{host}:{COMPUTERS_PORT}" if host else None,
    }


def info_of(address: str, report: Optional[dict]) -> dict:
    """What the peer with this address needs, of the network that it is in."""
    if ipaddress.ip_address(address) in computers_subnet(report):
        return computers_info(report)
    return server_info(report)


# -----------------------------------------------------------------------------
# The server (scripts/wireguard-console.py)
# -----------------------------------------------------------------------------
def _second(report: Optional[dict]) -> dict:
    """The part of the report about the network for computers. A server's
    program from before it was there says nothing about it."""
    return (report or {}).get("computers") or {}


def _peers(report: Optional[dict]) -> list[dict]:
    """The devices on both interfaces."""
    return [*(report or {}).get("peers", []), *_second(report).get("peers", [])]


def _is_report(report: dict) -> bool:
    if report.get("computers") and not _is_report(report["computers"]):
        return False
    there = report["interface"]
    if there is not None:
        if there["address"] is not None:
            ipaddress.ip_interface(there["address"])
        if not (_KEY.match(there["public_key"]) and isinstance(there["port"], int)):
            return False
    for peer in report["peers"]:
        if not _KEY.match(peer["key"]) or not isinstance(
            peer["seen"], (int, type(None))
        ):
            return False
        for net in peer["allowed"]:
            ipaddress.ip_network(net)
    return isinstance(report["why"], (str, type(None))) and all(
        isinstance(key, str) for key in report["refused"]
    )


def read_report(raw: bytes) -> dict:
    return server_orders.read_report(
        raw, "wireguard-console.py", _is_report, most=MAX_REPORT
    )


async def last_report(pool) -> Optional[dict]:
    async with pool.connection() as conn:
        cur = await conn.execute("SELECT report FROM nettrades_wireguard_server")
        return (await cur.fetchone())[0]


async def _by_hand(cur, report: Optional[dict]) -> list[str]:
    """The networks of the devices that somebody added on the server itself."""
    there = {p["key"]: p["allowed"] for p in _peers(report)}
    await cur.execute(
        "SELECT public_key FROM nettrades_wireguard_peer WHERE public_key = ANY(%s)",
        (list(there),),
    )
    for row in await cur.fetchall():
        del there[row["public_key"]]
    return [net for nets in there.values() for net in nets]


def _hosts(networks: list[str], net: ipaddress.IPv4Network) -> set:
    """The addresses of net that these networks take."""
    taken = set()
    for text in networks:
        other = ipaddress.ip_network(text)
        if other.version == net.version and other.overlaps(net):
            taken.update(other if other.subnet_of(net) else net)
    return taken


async def exchange(pool, report: dict) -> dict:
    """Keeps the server's report. Returns the peers that belong to the interface,
    and those of its peers that were revoked. computers: the same for the second
    interface with its address, or None when there should be none."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "UPDATE nettrades_wireguard_server"
            " SET report = %s, reported_at = clock_timestamp()",
            (Jsonb(report),),
        )
        on = await settings.value_on(conn, COMPUTERS_ON) == 1
        try:
            second = computers_subnet(report)
        except Invalid as e:
            # The page says so too. The people's network goes on.
            _logger.error("WireGuard settings: %s", e)
            second, on = None, False
        await cur.execute(
            "SELECT public_key AS key, allowed_ips::text[] AS allowed,"
            " coalesce(address <<= %s::inet, false) AS second"
            " FROM nettrades_wireguard_peer WHERE revoked_at IS NULL",
            (second and str(second),),
        )
        peers: dict[bool, list] = {False: [], True: []}
        for row in await cur.fetchall():
            peers[row.pop("second")].append(row)
        await cur.execute(
            "SELECT public_key FROM nettrades_wireguard_peer"
            " WHERE revoked_at IS NOT NULL AND public_key = ANY(%s)",
            ([p["key"] for p in _peers(report)],),
        )
        revoked = [row["public_key"] for row in await cur.fetchall()]
    answer: dict = {"peers": peers[False], "remove": revoked, "computers": None}
    if on and second:
        address = f"{second.network_address + 1}/{second.prefixlen}"
        answer["computers"] = {
            "address": address,
            "peers": peers[True],
            "remove": revoked,
        }
    return answer


# -----------------------------------------------------------------------------
# The administrator's page
# -----------------------------------------------------------------------------
_SCREEN = """
SELECT p.peer_id, p.name, p.public_key, host(p.address) AS address, p.created_at,
       coalesce(who.display_name, n.hostname, p.node_key) AS belongs_to,
       p.node_key IS NOT NULL AS is_node, count(*) OVER () AS many
  FROM nettrades_wireguard_peer p
  LEFT JOIN nettrades_principal who USING (principal_id)
  LEFT JOIN nettrades_rpc_node n USING (node_key)
 WHERE p.revoked_at IS NULL
   AND (%(q)s = '' OR strpos(lower(p.name || ' ' || host(p.address) || ' '
        || coalesce(who.display_name, n.hostname, p.node_key)), %(q)s) > 0)
 ORDER BY p.created_at DESC, p.peer_id LIMIT %(shown)s
"""


async def screen(pool, q: str = "") -> dict:
    """The peers, the newest first, and how each is on its interface: "waits"
    for the server's next visit, "on" it, "refused" there, or "off", when the
    network for computers is. seen: when the server heard from it."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        on = await settings.value_on(conn, COMPUTERS_ON) == 1
        await cur.execute("SELECT * FROM nettrades_wireguard_server")
        server = await cur.fetchone()
        await cur.execute(_SCREEN, {"q": q.strip().lower()[:200], "shown": SHOWN})
        rows = await cur.fetchall()
        report, at = server["report"], server["reported_at"]
        there = {p["key"]: p["seen"] for p in _peers(report)}
        await cur.execute(
            "SELECT count(*) FILTER (WHERE revoked_at IS NULL) AS on_it,"
            " count(*) FILTER (WHERE revoked_at IS NOT NULL) AS leaving"
            " FROM nettrades_wireguard_peer WHERE public_key = ANY(%s)",
            (list(there),),
        )
        counted = await cur.fetchone()
        info, second = server_info(report), computers_info(report)
        await cur.execute(
            "SELECT count(*) AS n FROM nettrades_wireguard_peer"
            " WHERE revoked_at IS NULL AND address <<= %s::inet",
            (second["subnet"],),
        )
        computers = (await cur.fetchone())["n"]
    refused = {*(report or {}).get("refused", []), *_second(report).get("refused", [])}
    peers = []
    for row in rows:
        key, seen = row["public_key"], there.get(row["public_key"])
        inside = ipaddress.ip_address(row["address"]) in ipaddress.ip_network(
            second["subnet"]
        )
        state = "refused" if key in refused else "on" if key in there else "waits"
        if inside and not on:
            state = "off"
        peers.append(
            {
                **{k: v for k, v in row.items() if k != "many"},
                "created_at": row["created_at"].isoformat(),
                "network": NETWORKS[inside],
                "state": state,
                "seen": seen
                and dt.datetime.fromtimestamp(seen, dt.timezone.utc).isoformat(),
            }
        )
    now = dt.datetime.now(dt.timezone.utc)
    return {
        "reported_at": at and at.isoformat(),
        "silent": at is not None and now - at > SILENT_AFTER,
        "why": report and report["why"],
        "running": bool(_interface(report)),
        **info,
        "computers": {
            "on": on,
            "why": _second(report).get("why"),
            "running": bool(_interface(_second(report))),
            "count": computers,
            **second,
        },
        "peers": peers,
        "count": rows[0]["many"] if rows else 0,
        # Revoked, and still there until the server's next visit.
        "leaving": counted["leaving"],
        "by_hand": len(there) - counted["on_it"] - counted["leaving"],
    }


async def owners(pool, q: str) -> list[dict]:
    """Who a new peer can be for: up to ten people and ten NODEs."""
    found = [
        {"principal_id": p["principal_id"], "name": p["name"], "about": p["email"]}
        for p in await people.find(pool, q, 10)
    ]
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT c.node_key, coalesce(n.hostname, c.node_key) AS name,"
            " c.endpoint AS about FROM nettrades_node_credential c"
            " LEFT JOIN nettrades_rpc_node n USING (node_key)"
            " WHERE c.revoked_at IS NULL AND strpos(lower(coalesce(n.hostname, '')"
            " || ' ' || c.node_key || ' ' || c.endpoint), %s) > 0"
            " ORDER BY name, node_key LIMIT 10",
            (q.strip().lower()[:200],),
        )
        return [*found, *await cur.fetchall()]
