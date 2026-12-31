"""NODE TLS on the Coordinator (issue #192).

The Coordinator serves NODE traffic (enrolment and signed heartbeats) on its
own TLS listener, with a certificate from a NODE certificate authority that
only the Coordinator holds. The enrolment token carries the SHA-256 of that
authority's public key, so a NODE checks the Coordinator from its very
first connection (the same model as kubeadm's --discovery-token-ca-cert-hash).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import os
import shutil
import socket
import ssl
import stat
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID

import node_tls


def _load(path):
    with open(path, "rb") as f:
        return x509.load_pem_x509_certificates(f.read())


def test_init_makes_an_authority_and_a_server_certificate(tmp_path):
    pin = node_tls.init(tmp_path, ["10.8.0.1", "coordinator.example"])
    ca = _load(tmp_path / node_tls.CA_CERT)[0]
    chain = _load(tmp_path / node_tls.SERVER_CERT)
    leaf = chain[0]

    # The pin is kubeadm's format: sha256 of the authority's public key.
    spki = ca.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    assert pin == "sha256:" + hashlib.sha256(spki).hexdigest()
    assert node_tls.pin_of(tmp_path) == pin

    # The authority signs certificates and nothing below it can.
    bc = ca.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert bc.ca and bc.path_length == 0
    # The server certificate is not an authority, is for servers only, and
    # names the addresses the NODEs connect to.
    assert not leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    eku = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert list(eku) == [ExtendedKeyUsageOID.SERVER_AUTH]
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert [str(i) for i in san.get_values_for_type(x509.IPAddress)] == ["10.8.0.1"]
    assert san.get_values_for_type(x509.DNSName) == ["coordinator.example"]
    leaf.verify_directly_issued_by(ca)
    # The served chain includes the authority, so a NODE that has only the
    # pin can find it in the handshake.
    assert chain[1] == ca


def test_private_keys_are_readable_by_the_owner_only(tmp_path):
    node_tls.init(tmp_path, ["10.8.0.1"])
    ca_dir = node_tls.default_ca_dir(tmp_path)
    for path in (ca_dir / node_tls.CA_KEY, tmp_path / node_tls.SERVER_KEY):
        mode = stat.S_IMODE(os.stat(path).st_mode)
        assert mode == 0o600, (path, oct(mode))


def test_renewing_keeps_the_authority_and_the_pin(tmp_path):
    pin = node_tls.init(tmp_path, ["10.8.0.1"])
    first = _load(tmp_path / node_tls.SERVER_CERT)[0]
    assert node_tls.init(tmp_path, ["10.8.0.1", "10.8.0.2"]) == pin
    second = _load(tmp_path / node_tls.SERVER_CERT)[0]
    assert first.serial_number != second.serial_number


def test_only_taking_over_raises_the_number_of_the_installation(tmp_path, monkeypatch):
    """#669: two computers can have the authority, and one is in force."""

    def at(second):
        when = dt.datetime.fromtimestamp(second, dt.timezone.utc)
        monkeypatch.setattr(node_tls, "_now", lambda: when)

    first, second = tmp_path / "first" / "tls", tmp_path / "second" / "tls"
    assert node_tls.in_force(first) == 0
    at(1_800_000_000)
    node_tls.init(first, ["10.8.0.1"])
    assert node_tls.in_force(first) == 1_800_000_000
    shutil.copytree(tmp_path / "first", tmp_path / "second")  # the recovery kit

    # Renewed later, the first one is still the one from then.
    at(1_800_900_000)
    node_tls.init(first, ["10.8.0.1", "ai.example.org"])
    assert node_tls.in_force(first) == 1_800_000_000

    at(1_800_500_000)
    args = ["init", "--dir", str(second), "--name", "10.8.0.2", "--take-over"]
    assert node_tls.main(args) == 0
    assert node_tls.in_force(second) == 1_800_500_000
    # Also with a clock that is behind.
    at(1_700_000_000)
    assert node_tls.main(args) == 0
    assert node_tls.in_force(second) == 1_800_500_001
    # The authority signed the number, and the certificate is still one.
    leaf, ca = _load(second / node_tls.SERVER_CERT)
    leaf.verify_directly_issued_by(ca)


def test_a_certificate_from_before_the_numbers_has_none(tmp_path, monkeypatch):
    monkeypatch.setattr(node_tls, "in_force", lambda _: 0)
    node_tls.init(tmp_path, ["10.8.0.1"])
    node_tls.init(tmp_path, ["10.8.0.1"])  # renewed: no number, as before
    monkeypatch.undo()
    assert node_tls.in_force(tmp_path) == 0
    node_tls.init(tmp_path, ["10.8.0.1"], take_over=True)
    assert node_tls.in_force(tmp_path) > 1_700_000_000


def test_names_must_be_addresses_or_host_names(tmp_path):
    for bad in ([], ["0.0.0.0"], ["::"], ["bad name"], ["*.example"], ["a/b"]):
        with pytest.raises(ValueError):
            node_tls.init(tmp_path, bad)


def test_a_client_with_the_authority_completes_a_handshake(tmp_path):
    """The files work with Python's ssl module, which uvicorn uses."""
    node_tls.init(tmp_path, ["127.0.0.1"])
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(
        tmp_path / node_tls.SERVER_CERT, tmp_path / node_tls.SERVER_KEY
    )
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]

    def serve():
        conn, _ = listener.accept()
        try:
            with server_ctx.wrap_socket(conn, server_side=True) as s:
                s.recv(1)
        except ssl.SSLError:
            pass

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    client_ctx = ssl.create_default_context(cafile=str(tmp_path / node_tls.CA_CERT))
    client_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    with socket.create_connection(("127.0.0.1", port)) as raw:
        with client_ctx.wrap_socket(raw, server_hostname="127.0.0.1") as s:
            assert s.version() == "TLSv1.3"
            s.send(b"x")
    t.join(5)
    listener.close()


def test_join_token_carries_the_authority(tmp_path):
    """The join token carries the authority's certificate itself, so the NODE
    checks the Coordinator with the standard certificate check against that
    one authority."""
    node_tls.init(tmp_path, ["10.8.0.1"])
    der = node_tls.ca_cert_der(tmp_path)
    joined = node_tls.join_token("tok-EN_abc123", der)
    assert joined.startswith("nte2.tok-EN_abc123.")
    assert len(joined) < 1024
    assert node_tls.split_join_token(joined) == ("tok-EN_abc123", der)
    ca_b64 = joined.split(".")[2]
    for bad in (
        "tok",
        "nte2.tok",
        "nte1.tok." + ca_b64,
        "nte2.tok.zz",
        "nte2.tok." + ca_b64[:-8],
        "nte2.." + ca_b64,
    ):
        with pytest.raises(ValueError):
            node_tls.split_join_token(bad)
    with pytest.raises(ValueError):
        node_tls.join_token("has.dot", der)
    # The server certificate is not an authority, so it is not accepted.
    server = x509.load_pem_x509_certificate(
        (tmp_path / node_tls.SERVER_CERT).read_bytes()
    ).public_bytes(serialization.Encoding.DER)
    with pytest.raises(ValueError):
        node_tls.join_token("tok", server)


async def _call(asgi, path, client=("10.8.0.5", 40000), scheme="https"):
    """Run one request through an ASGI app; return (status, scope seen)."""
    seen = {}

    async def inner(scope, receive, send):
        seen.update(scope)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "path": path,
        "method": "POST",
        "headers": [],
        "client": client,
        "scheme": scheme,
    }
    await asgi(inner)(scope, receive, send)
    return sent[0]["status"], seen


def test_node_listener_serves_node_routes_only():
    for path in node_tls.NODE_PATHS:
        status, seen = asyncio.run(_call(node_tls.node_listener_app, path))
        assert status == 200, path
        assert seen["state"][node_tls.SCOPE_FLAG] is True
    for path in ("/v1/chat/completions", "/nodes/enrolment-tokens", "/nodes/x/revoke"):
        status, seen = asyncio.run(_call(node_tls.node_listener_app, path))
        assert status == 404, path
        assert not seen


def test_came_over_node_tls():
    assert node_tls.came_over_node_tls({"state": {node_tls.SCOPE_FLAG: True}})
    assert not node_tls.came_over_node_tls({"state": {}})
    assert not node_tls.came_over_node_tls({})


def test_plain_node_traffic_only_from_loopback():
    """On the plain listener, NODE routes are for the same computer only."""
    ok = node_tls.plain_node_request_allowed
    assert ok("127.0.0.1") and ok("::1")
    for host in ("10.8.0.5", "192.168.1.9", "203.0.113.7", "testclient", "", None):
        assert not ok(host), host


def test_the_node_listener_accepts_tls_1_3_only(tmp_path):
    """Both ends are NETTRADES code, so the NODE listener needs no older
    protocol: a client limited to TLS 1.2 is refused, TLS 1.3 works."""
    import asyncio

    from fastapi import FastAPI

    node_tls.init(tmp_path, ["127.0.0.1"])
    port = _free_port()

    def handshake(max_version):
        ctx = ssl.create_default_context(cafile=str(tmp_path / node_tls.CA_CERT))
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.maximum_version = max_version
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with ctx.wrap_socket(raw, server_hostname="127.0.0.1") as s:
                return s.version()

    async def run():
        server, task = node_tls.start_node_listener(
            FastAPI(), tmp_path, "127.0.0.1", port
        )
        try:
            for _ in range(200):
                if server.started:
                    break
                await asyncio.sleep(0.02)
            assert server.started
            loop = asyncio.get_running_loop()
            assert (
                await loop.run_in_executor(None, handshake, ssl.TLSVersion.TLSv1_3)
                == "TLSv1.3"
            )
            with pytest.raises(ssl.SSLError):
                await loop.run_in_executor(None, handshake, ssl.TLSVersion.TLSv1_2)
        finally:
            await node_tls.stop_node_listener(server, task)

    asyncio.run(run())


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_authority_key_is_kept_apart_from_the_served_files(tmp_path):
    """The running Coordinator mounts only `directory`: the certificate,
    its key and the authority's certificate. The authority's private key is
    in ca_dir, which only init-node-tls.sh mounts, so a service that is
    compromised can't issue certificates."""
    served, ca_dir = tmp_path / "node-tls", tmp_path / "node-tls-ca"
    pin = node_tls.init(served, ["127.0.0.1"], ca_dir=ca_dir)
    assert not (served / node_tls.CA_KEY).exists()
    assert sorted(p.name for p in served.iterdir()) == [
        node_tls.CA_CERT,
        node_tls.SERVER_CERT,
        node_tls.SERVER_KEY,
    ]
    assert stat.S_IMODE((ca_dir / node_tls.CA_KEY).stat().st_mode) == 0o600
    assert stat.S_IMODE(ca_dir.stat().st_mode) == 0o700
    assert node_tls.pin_of(served) == pin
    # Renewal with the key in place keeps the authority, so the pin.
    assert node_tls.init(served, ["127.0.0.1", "10.8.0.1"], ca_dir=ca_dir) == pin


def test_renewal_without_the_authority_key_says_where_to_put_it(tmp_path):
    served, ca_dir = tmp_path / "node-tls", tmp_path / "node-tls-ca"
    node_tls.init(served, ["127.0.0.1"], ca_dir=ca_dir)
    before = (served / node_tls.SERVER_CERT).read_bytes()
    (ca_dir / node_tls.CA_KEY).unlink()  # moved offline, for example
    with pytest.raises(ValueError, match="put it back"):
        node_tls.init(served, ["127.0.0.1"], ca_dir=ca_dir)
    # Nothing served was touched, and no new authority was made.
    assert (served / node_tls.SERVER_CERT).read_bytes() == before
    assert not (ca_dir / node_tls.CA_KEY).exists()


def test_an_authority_key_left_with_the_served_files_is_moved(tmp_path):
    """The first layout kept ca.key with the served files; init moves it."""
    served, ca_dir = tmp_path / "node-tls", tmp_path / "node-tls-ca"
    pin = node_tls.init(served, ["127.0.0.1"], ca_dir=ca_dir)
    os.replace(ca_dir / node_tls.CA_KEY, served / node_tls.CA_KEY)
    assert node_tls.init(served, ["127.0.0.1"], ca_dir=ca_dir) == pin
    assert not (served / node_tls.CA_KEY).exists()
    assert (ca_dir / node_tls.CA_KEY).exists()
