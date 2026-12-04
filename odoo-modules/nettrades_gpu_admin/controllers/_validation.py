# -*- coding: utf-8 -*-
"""Pure input validation for the GPU registration API (no Odoo imports, so it
can be unit-tested without an Odoo environment)."""

import ipaddress
import re

_NODE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")


def validate_lan_ip(value):
    """Return the canonical string for a spoke-supplied LAN address, or raise ValueError.

    In LAN mode the spoke chooses its own address and the hub stores it and
    later writes it into rpc.env as an RPC backend the master will connect to.
    It must therefore be a plain private IPv4 address: not a hostname, not a
    public address, not loopback/link-local/multicast/unspecified, and never
    anything containing separators or line breaks.
    """
    if not isinstance(value, str):
        raise ValueError("subnet_ip must be a string")
    try:
        ip = ipaddress.IPv4Address(value.strip())
    except ValueError as e:
        raise ValueError(f"subnet_ip is not a valid IPv4 address: {value!r}") from e
    if (ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_unspecified or ip.is_reserved or not ip.is_private):
        raise ValueError(f"subnet_ip must be a private LAN address, got {ip}")
    return str(ip)


def validate_node_name(value):
    if not isinstance(value, str) or not _NODE_NAME.match(value):
        raise ValueError(f"invalid node name: {value!r}")
    return value
