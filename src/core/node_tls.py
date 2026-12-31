# =============================================================================
# FILE: src/core/node_tls.py
# PURPOSE:
#   TLS between NODEs and the Coordinator. From its first connection, a
#   NODE trusts only the Coordinator's own NODE authority (issue #192).
#
#   The Coordinator keeps its own NODE certificate authority, separate from
#   the public certificate the reverse proxy gets from Let's Encrypt (that
#   one gets a new key at every renewal, so it cannot be pinned). The
#   authority signs one server certificate for the addresses NODEs connect
#   to. NODE traffic (enrolment, signed heartbeats and models) is served on its own
#   TLS listener with that certificate (start_node_listener()).
#
#   An enrolment token is handed out as a join token,
#   "nte2.<token>.<authority>", where <authority> is the authority's
#   certificate (DER, base64url without padding, about 550 characters). One
#   string gives the NODE both the token and the authority it must trust.
#   The NODE uses the standard certificate check with that authority as its
#   only trusted root, for the address it dialled, before it sends the
#   token; the operating system's authorities play no part.
#
#   The pin, the SHA-256 of the authority's public key written
#   "sha256:<64 hex>" (as kubeadm's --discovery-token-ca-cert-hash), is a
#   short fingerprint of the authority for people to compare.
#
#   Renewing the server certificate (init() again) keeps the authority,
#   and so its pin: enrolled NODEs need nothing. Replacing the authority means
#   enrolling every NODE again.
#
#   One installation is in force (#669). An organisation's Coordinator can move
#   to another computer with its authority, so two computers can have it. The
#   server certificate therefore carries a number, signed by the authority like
#   the rest of it: the second in which this installation took over. A NODE
#   refuses a lower number than the highest it has seen, while it connects and
#   before it sends anything. Renewing keeps the number; init(take_over=True)
#   raises it, and restore.sh does that when it restores a recovery kit.
#
#   Files in the TLS directory (NODE_TLS_DIR), the only one the running
#   Coordinator mounts:
#     ca.crt      the authority (public); the pin is its key's hash
#     server.crt  server certificate followed by ca.crt
#     server.key  its private key, 0600
#
#   The authority's private key is in a separate directory (ca_dir, mode
#   700), which only init-node-tls.sh mounts, for the seconds it takes to
#   issue a certificate:
#     ca.key      0600. A running service that is compromised can't issue
#                 certificates. It can be kept offline between renewals:
#                 put it back to renew. Back it up: without it, a new
#                 authority means enrolling every NODE again.
#
#   Command line (run once on the Coordinator, again to renew or add names):
#     python node_tls.py init --dir DIR [--ca-dir CA_DIR] --name 10.8.0.1 ...
#     python node_tls.py init --take-over ...   (in place of another computer)
#     python node_tls.py pin --dir DIR
#   CA_DIR defaults to DIR's name followed by "-ca", next to it.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import datetime
import hashlib
import ipaddress
import logging
import os
import re
import ssl
import sys
from pathlib import Path
from typing import Optional

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

logger = logging.getLogger(__name__)

CA_CERT = "ca.crt"
CA_KEY = "ca.key"
SERVER_CERT = "server.crt"
SERVER_KEY = "server.key"

# The authority lives ten years; the server certificate 397 days, the
# longest browsers accept, so the same renewal habit works for both.
CA_DAYS = 3650
SERVER_DAYS = 397

# In the server certificate, as an address that names nothing on a network.
# The NODE reads the same (nettrades-node/internal/coordlink/inforce.go).
IN_FORCE = "urn:nettrades:in-force:"

# Routes served on the NODE listener. Everything else answers 404 there, so
# the administrator API is never reachable on the address NODEs use.
NODE_PATHS = (
    "/nodes/enrol",
    "/nodes/heartbeat",
    "/nodes/models",
    "/nodes/models/file",
    "/nodes/work",
    "/nodes/work/answer",
    "/health",
)
# Set in the request scope's state by the NODE listener.
SCOPE_FLAG = "nettrades_node_tls"
# Default port of the NODE listener.
DEFAULT_PORT = 8443

# "nte2": the token carries the authority's certificate ("nte1", only ever
# on a development branch, carried the pin alone).
JOIN_PREFIX = "nte2"
_PIN_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_HOST_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Certificates
# ---------------------------------------------------------------------------
def _pin(cert: x509.Certificate) -> str:
    spki = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return "sha256:" + hashlib.sha256(spki).hexdigest()


def _write_private(path: Path, data: bytes) -> None:
    """Write a file readable by the owner only, replacing it atomically."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _write_public(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def _names(names: list[str]) -> list[x509.GeneralName]:
    """Check the names NODEs use to reach the Coordinator."""
    if not names:
        raise ValueError("give at least one address or host name NODEs connect to")
    out: list[x509.GeneralName] = []
    for n in names:
        try:
            ip = ipaddress.ip_address(n)
        except ValueError:
            if not _HOST_RE.match(n):
                raise ValueError(f"{n!r} is not an IP address or a host name") from None
            out.append(x509.DNSName(n.lower()))
            continue
        if ip.is_unspecified or ip.is_multicast:
            raise ValueError(f"{n!r} is not an address a NODE can connect to")
        out.append(x509.IPAddress(ip))
    return out


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _make_ca(
    directory: Path, ca_dir: Path
) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "NETTRADES Coordinator NODE CA")]
    )
    now = _now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=CA_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    _write_private(
        ca_dir / CA_KEY,
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    _write_public(directory / CA_CERT, cert.public_bytes(serialization.Encoding.PEM))
    return cert, key


def _load_ca(
    directory: Path, ca_dir: Path
) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    cert = x509.load_pem_x509_certificate((directory / CA_CERT).read_bytes())
    key_path = ca_dir / CA_KEY
    if not key_path.exists():
        raise ValueError(
            f"the authority's private key is not in {key_path}: put it back there "
            "(from your offline copy or backup) to renew the certificate. Making a "
            "new authority would mean enrolling every NODE again."
        )
    key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or (
        key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        != cert.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    ):
        raise ValueError(f"{key_path} is not the key of {directory / CA_CERT}")
    return cert, key


def default_ca_dir(directory) -> Path:
    """Where the authority's key is kept when no ca_dir is given: next to
    directory, with "-ca" after its name (secrets/node-tls-ca)."""
    directory = Path(directory)
    return directory.with_name(directory.name + "-ca")


def in_force(directory) -> int:
    """The number of the installation in directory (see the file header); 0 when
    its certificate has none, as those from before there were numbers."""
    path = Path(directory) / SERVER_CERT
    if not path.exists():
        return 0
    cert = x509.load_pem_x509_certificate(path.read_bytes())
    try:
        names = cert.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
    except x509.ExtensionNotFound:
        return 0
    for uri in names.get_values_for_type(x509.UniformResourceIdentifier):
        number = uri.removeprefix(IN_FORCE)
        if number != uri and re.fullmatch(r"[1-9][0-9]{0,14}", number):
            return int(number)
    return 0


def init(directory, names: list[str], ca_dir=None, take_over: bool = False) -> str:
    """Make the authority if there is none, issue a server certificate for
    names, and return the pin. Running it again renews the server
    certificate and keeps the authority, so the pin does not change.

    The number of the installation stays too, unless take_over: then this one
    is in force, and the NODEs that have seen it refuse the one before.

    The authority's key goes to ca_dir (default_ca_dir), never to
    directory, which is what the running Coordinator mounts."""
    directory = Path(directory)
    ca_dir = Path(ca_dir) if ca_dir is not None else default_ca_dir(directory)
    general_names = _names(names)  # check before writing anything
    for d in (directory, ca_dir):
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
    # The first layout kept the key with the served files: move it.
    if (directory / CA_KEY).exists() and not (ca_dir / CA_KEY).exists():
        os.replace(directory / CA_KEY, ca_dir / CA_KEY)
    if (directory / CA_CERT).exists():
        ca_cert, ca_key = _load_ca(directory, ca_dir)
    else:
        ca_cert, ca_key = _make_ca(directory, ca_dir)

    key = ec.generate_private_key(ec.SECP256R1())
    now = _now()
    number = in_force(directory)
    if take_over or not (directory / SERVER_CERT).exists():
        # The time, because the one before can have a number that isn't known
        # here: its computer may be lost, and the recovery kit older.
        number = max(number + 1, int(now.timestamp()))
    if number:
        general_names.append(x509.UniformResourceIdentifier(f"{IN_FORCE}{number}"))
    cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name(
                [x509.NameAttribute(NameOID.COMMON_NAME, "NETTRADES Coordinator")]
            )
        )
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=SERVER_DAYS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(x509.SubjectAlternativeName(general_names), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    # Key first: a server.crt never points at a key that is not there yet.
    _write_private(
        directory / SERVER_KEY,
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    _write_public(
        directory / SERVER_CERT,
        cert.public_bytes(serialization.Encoding.PEM)
        + ca_cert.public_bytes(serialization.Encoding.PEM),
    )
    return _pin(ca_cert)


def pin_of(directory) -> str:
    """The pin of the authority in directory."""
    cert = x509.load_pem_x509_certificate((Path(directory) / CA_CERT).read_bytes())
    return _pin(cert)


def ca_cert_der(directory) -> bytes:
    """The authority's certificate in directory, DER-encoded."""
    cert = x509.load_pem_x509_certificate((Path(directory) / CA_CERT).read_bytes())
    return cert.public_bytes(serialization.Encoding.DER)


def configured_dir() -> Optional[Path]:
    """NODE_TLS_DIR, when it holds a server certificate; otherwise None."""
    d = os.getenv("NODE_TLS_DIR", "").strip()
    if not d:
        return None
    p = Path(d)
    if not (p / SERVER_CERT).is_file() or not (p / SERVER_KEY).is_file():
        return None
    return p


# ---------------------------------------------------------------------------
# Join tokens
# ---------------------------------------------------------------------------
def _check_authority(der: bytes) -> None:
    """ValueError unless der is a certificate authority's certificate."""
    try:
        cert = x509.load_der_x509_certificate(der)
        ca = cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except (ValueError, x509.ExtensionNotFound):
        raise ValueError("not a certificate authority's certificate") from None
    if not ca:
        raise ValueError("not a certificate authority's certificate")


def join_token(token: str, ca_der: bytes) -> str:
    """'nte2.<token>.<authority>': the enrolment token and the authority's
    certificate (DER, base64url without padding) in one string."""
    if "." in token or not token:
        raise ValueError("enrolment token must not be empty or contain '.'")
    _check_authority(ca_der)
    b64 = base64.urlsafe_b64encode(ca_der).rstrip(b"=").decode("ascii")
    return f"{JOIN_PREFIX}.{token}.{b64}"


def split_join_token(joined: str) -> tuple[str, bytes]:
    """(token, authority DER) from a join token; ValueError if it is not one."""
    parts = joined.split(".")
    if len(parts) != 3 or parts[0] != JOIN_PREFIX or not parts[1]:
        raise ValueError("not a NETTRADES join token")
    b64 = parts[2]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", b64):
        raise ValueError("join token has no valid authority")
    try:
        der = base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4))
    except (binascii.Error, ValueError):
        raise ValueError("join token has no valid authority") from None
    _check_authority(der)
    return parts[1], der


# ---------------------------------------------------------------------------
# The NODE listener
# ---------------------------------------------------------------------------
def node_listener_app(app):
    """Wrap an ASGI app so it serves NODE_PATHS only, marking each request
    as having come over the NODE TLS listener. Any other path gets 404
    without reaching the app."""

    async def wrapped(scope, receive, send):
        if scope.get("type") == "lifespan":
            # The main listener runs the app's lifespan; this one must not
            # start it a second time.
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
                message = await receive()
            if message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
            return
        if scope.get("type") != "http" or scope.get("path") not in NODE_PATHS:
            if scope.get("type") == "http":
                await send(
                    {
                        "type": "http.response.start",
                        "status": 404,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                await send(
                    {"type": "http.response.body", "body": b'{"detail":"Not Found"}'}
                )
            return
        scope = dict(scope)
        state = dict(scope.get("state") or {})
        state[SCOPE_FLAG] = True
        scope["state"] = state
        await app(scope, receive, send)

    return wrapped


def came_over_node_tls(scope) -> bool:
    return bool((scope.get("state") or {}).get(SCOPE_FLAG))


def plain_node_request_allowed(client_host: Optional[str]) -> bool:
    """On the plain listener, NODE routes answer the same computer only.
    Every other NODE uses the TLS listener."""
    try:
        return ipaddress.ip_address(client_host or "").is_loopback
    except ValueError:
        return False


def start_node_listener(app, directory: Path, host: str, port: int):
    """Start serving the NODE routes of app over TLS in the running event
    loop. Returns (server, task); stop with stop_node_listener()."""
    import contextlib

    import uvicorn

    class _NodeServer(uvicorn.Server):
        # The main server owns SIGINT/SIGTERM and stops this one from its
        # lifespan, so this one must not take the signal handlers over.
        @contextlib.contextmanager
        def capture_signals(self):
            yield

    config = uvicorn.Config(
        node_listener_app(app),
        host=host,
        port=port,
        ssl_certfile=str(directory / SERVER_CERT),
        ssl_keyfile=str(directory / SERVER_KEY),
        # The NODE's address is the connection's address. No proxy sits in
        # front of this listener, so forwarded headers are never trusted.
        proxy_headers=False,
        lifespan="off",
        server_header=False,
        log_config=None,
    )
    # Both ends of this listener are NETTRADES code, so it needs no older
    # protocol: TLS 1.3 only. load() builds the SSL context; serve() keeps
    # a loaded config as it is.
    config.load()
    config.ssl.minimum_version = ssl.TLSVersion.TLSv1_3
    server = _NodeServer(config)
    return server, asyncio.create_task(server.serve())


async def stop_node_listener(server, task, timeout: float = 10.0) -> None:
    """Ask the NODE listener to finish its requests and stop."""
    server.should_exit = True
    try:
        await asyncio.wait_for(task, timeout)
    except asyncio.TimeoutError:
        task.cancel()
        logger.warning("NODE TLS listener did not stop within %.0fs", timeout)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="NODE TLS for the Coordinator (#192)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("init", help="make the authority if needed; issue or renew")
    pi.add_argument("--dir", required=True)
    pi.add_argument(
        "--ca-dir",
        help="where the authority's private key is kept (default: DIR-ca)",
    )
    pi.add_argument(
        "--name",
        action="append",
        default=[],
        help="an address or host name NODEs connect to; repeat for several",
    )
    pi.add_argument(
        "--take-over",
        action="store_true",
        help="this installation is in force now, in place of one on another computer",
    )
    pp = sub.add_parser("pin", help="print the authority's fingerprint (its pin)")
    pp.add_argument("--dir", required=True)
    a = p.parse_args(argv)
    try:
        if a.cmd == "init":
            pin = init(a.dir, a.name, ca_dir=a.ca_dir, take_over=a.take_over)
        else:
            pin = pin_of(a.dir)
    except (ValueError, OSError) as e:
        print(f"node_tls: {e}", file=sys.stderr)
        return 2
    print(pin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
