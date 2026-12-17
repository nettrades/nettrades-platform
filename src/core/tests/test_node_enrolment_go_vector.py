"""The Go NODE daemon's signed heartbeat passes the Coordinator's checks.

nettrades-netsvc/internal/coordlink signs heartbeats in Go (#181). Its
test vector, testdata/heartbeat_vector.json, holds a token the Go code
signed with a fixed key. These tests run that token through
node_enrolment.verify_heartbeat, so the Go client and the Python
Coordinator can't drift apart. The Go test fails if the Go code stops
producing exactly this token.
"""

from __future__ import annotations

import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from conftest import REPO
from node_enrolment import (
    HeartbeatAuthError,
    ReplayCache,
    public_key_text,
    verify_heartbeat,
)

VECTOR = (
    REPO
    / "nettrades-netsvc"
    / "internal"
    / "coordlink"
    / "testdata"
    / "heartbeat_vector.json"
)


@pytest.fixture(scope="module")
def vector():
    return json.loads(VECTOR.read_text())


def test_public_key_text_matches_the_go_encoding(vector):
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(vector["seed_hex"]))
    assert public_key_text(key.public_key()) == vector["public_key"]


def test_go_signed_heartbeat_is_accepted(vector):
    claims = verify_heartbeat(
        vector["token"],
        vector["body"].encode(),
        vector["public_key"],
        vector["node_key"],
        ReplayCache(),
        now=vector["iat"],
    )
    assert claims["iss"] == vector["node_key"]
    assert claims["exp"] - claims["iat"] == vector["lifetime"]
    assert claims["jti"] == vector["jti"]


@pytest.mark.parametrize(
    "change",
    ["body", "node_key", "public_key", "too_late"],
)
def test_go_signed_heartbeat_is_refused_when_anything_changes(vector, change):
    args = {
        "token": vector["token"],
        "body": vector["body"].encode(),
        "public_key": vector["public_key"],
        "node_key": vector["node_key"],
        "now": vector["iat"],
    }
    if change == "body":
        args["body"] = vector["body"].replace("false", "true").encode()
    elif change == "node_key":
        args["node_key"] = "nd-ffffffffffffffff"
    elif change == "public_key":
        other = Ed25519PrivateKey.from_private_bytes(bytes(32))
        args["public_key"] = public_key_text(other.public_key())
    elif change == "too_late":
        args["now"] = vector["iat"] + 3600
    with pytest.raises(HeartbeatAuthError):
        verify_heartbeat(
            args["token"],
            args["body"],
            args["public_key"],
            args["node_key"],
            ReplayCache(),
            now=args["now"],
        )
