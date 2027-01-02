"""A small mail server for the tests: SMTP with STARTTLS or TLS and a
certificate of its own authority. It keeps what it takes, and a test can tell it
to refuse, to ask for patience, or to break the connection at a point."""

from __future__ import annotations

import base64
import datetime as dt
import ipaddress
import socket
import ssl
import threading

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

USER, PASSWORD = "nettrades", "the-mail-password"


def _certificates(folder, address):
    """The authority as PEM, and a file with the server's certificate and key."""
    now = dt.datetime.now(dt.timezone.utc)

    def name(text):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])

    def made(subject, issuer, key, signer, *more):
        build = (
            x509.CertificateBuilder()
            .subject_name(name(subject))
            .issuer_name(name(issuer))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=30))
        )
        for extension, critical in more:
            build = build.add_extension(extension, critical)
        return build.sign(signer, hashes.SHA256())

    authority, key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    ski = x509.SubjectKeyIdentifier.from_public_key(authority.public_key())
    usage = x509.KeyUsage(False, False, False, False, False, True, True, False, False)
    ca = made(
        "Test authority",
        "Test authority",
        authority,
        authority,
        (x509.BasicConstraints(True, None), True),
        (ski, False),
        (usage, True),
    )
    names = [x509.IPAddress(ipaddress.ip_address(address))]
    own = made(
        "mail",
        "Test authority",
        key,
        authority,
        (x509.SubjectAlternativeName(names), False),
        (
            x509.AuthorityKeyIdentifier.from_issuer_public_key(authority.public_key()),
            False,
        ),
    )
    pem = serialization.Encoding.PEM
    path = folder / "mail-server.pem"
    path.write_bytes(
        own.public_bytes(pem)
        + key.private_bytes(
            pem,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return ca.public_bytes(pem).decode(), path


class MailServer:
    def __init__(self, folder, *, tls=False, starttls=True, address="127.0.0.1"):
        self.ca, path = _certificates(folder, address)
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._context.load_cert_chain(path)
        self._tls, self._starttls = tls, starttls
        self.mails: list[tuple[str, bytes]] = []  # (to, text)
        self.commands: list[str] = []
        self.sessions = 0
        self.rcpt = {}  # address: the answer instead of 250
        self.sender = "250 ok"
        self.taken = "250 taken"  # after the text; None: the connection breaks
        self.data = "354 go on"
        self._socket = socket.create_server((address, 0))
        self.port = self._socket.getsockname()[1]
        threading.Thread(target=self._listen, daemon=True).start()

    def close(self):
        if self._socket.fileno() == -1:
            return
        # A thread in accept() isn't woken by close() alone.
        self._socket.shutdown(socket.SHUT_RDWR)
        self._socket.close()

    def _listen(self):
        while True:
            try:
                connection, _ = self._socket.accept()
            except OSError:
                return
            threading.Thread(
                target=self._safely, args=(connection,), daemon=True
            ).start()

    def _safely(self, connection):
        try:
            self._talk(connection)
        except (OSError, ValueError):
            pass
        finally:
            connection.close()

    def _talk(self, connection):
        self.sessions += 1
        connection.settimeout(10)
        encrypted = self._tls
        if encrypted:
            connection = self._context.wrap_socket(connection, server_side=True)
        lines = connection.makefile("rb")

        def say(text):
            connection.sendall(text.encode() + b"\r\n")

        say("220 mail.example.org")
        to = ""
        while line := lines.readline():
            text = line.decode().strip()
            verb = text.split(" ")[0].upper()
            self.commands.append(f"{verb}{'' if encrypted else ' (open)'}")
            if verb == "EHLO":
                offers = ["mail.example.org", "8BITMIME"]
                if encrypted:
                    offers.append("AUTH PLAIN")
                elif self._starttls:
                    offers.append("STARTTLS")
                for i, offer in enumerate(offers):
                    say(f"250{' ' if i == len(offers) - 1 else '-'}{offer}")
            elif verb == "STARTTLS":
                say("220 go on")
                connection = self._context.wrap_socket(connection, server_side=True)
                lines, encrypted = connection.makefile("rb"), True
            elif verb == "AUTH":
                given = base64.b64decode(text.split(" ")[2]).decode()
                # Keycloak also names whom it acts for: itself (RFC 4616).
                right = given.removeprefix(USER) == f"\0{USER}\0{PASSWORD}"
                say("235 welcome" if right else f"535 no {given[1:]}")
            elif verb == "MAIL":
                say(self.sender)
            elif verb == "RCPT":
                to = text.split("<")[1].split(">")[0]
                say(self.rcpt.get(to, "250 ok"))
            elif verb == "DATA":
                say(self.data)
                if not self.data.startswith("354"):
                    continue
                body = b""
                while (part := lines.readline()) != b".\r\n":
                    body += part
                if self.taken is None:
                    return
                if self.taken.startswith("250"):
                    self.mails.append((to, body))
                say(self.taken)
            elif verb == "QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")
