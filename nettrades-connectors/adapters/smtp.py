# =============================================================================
# FILE: nettrades-connectors/adapters/smtp.py
# PURPOSE:
#   The organisation's own mail server (#624). The Coordinator sends its
#   notifications through it. It isn't a business system: agents can't use it,
#   and it isn't on the list of what can be connected.
#
#     endpoint   smtp://host:587    the connection becomes encrypted (STARTTLS)
#                smtps://host:465   it is encrypted from the first byte
#     user, api_key                 may both be empty, for a server that knows
#                                   this computer by its address
#
#   ALWAYS ENCRYPTED, with the certificate checked. A server that offers no
#   encryption gets neither the password nor a mail.
#
#   send() says for each mail what has become of it, because a mail can't be
#   taken back and mustn't be sent twice:
#
#     sent      the server has taken it
#     refused   the server will never take it, for example an unknown address
#     later     it has certainly not taken it; it can be tried again
#     unknown   the connection broke after the text had been sent
#
#   smtplib waits, so it works in threads, AT_ONCE of them at most.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import re
import smtplib
import ssl
import time
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP as WIRE
from email.utils import formatdate
from urllib.parse import urlsplit

from gateway import steps
from gateway.errors import ConnectorError
from gateway.web import tls

PORTS = (25, 465, 587, 2525)
AT_ONCE = 2
TIMEOUT = 15.0  # for each answer of the server
WAIT_FOR_A_TURN = 20.0
PATIENCE = 60.0  # for one call; what is left then is "later"
MOST = 50  # mails in one call
_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9.-]{1,253}")
_ID = re.compile(r"[A-Za-z0-9._-]{1,100}")


def address(value) -> str:
    if not isinstance(value, str) or not _ADDRESS.fullmatch(value):
        raise ConnectorError("invalid", "this isn't an e-mail address")
    return value


def written(mail: dict, sender: str, sender_name: str) -> EmailMessage:
    """The mail as text. The library refuses a line break in a header."""
    user, domain = address(sender).rsplit("@", 1)
    message = EmailMessage(policy=WIRE)
    try:
        if not _ID.fullmatch(mail["id"]):
            raise ValueError
        message["From"] = Address(sender_name, user, domain)
        message["To"] = Address(addr_spec=address(mail["to"]))
        message["Subject"] = mail["subject"]
        message["Date"] = formatdate()
        # The same for the same mail, so that a server can recognise it.
        message["Message-ID"] = f"<{mail['id']}@{domain}>"
        # No answers of absent people, and no warnings about them.
        message["Auto-Submitted"] = "auto-generated"
        message["X-Auto-Response-Suppress"] = "All"
        message.set_content(mail["text"], cte="quoted-printable")
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise ConnectorError("invalid", "this mail can't be written") from None
    return message


def _why(e: Exception) -> ConnectorError:
    """What went wrong before a mail was sent, without the server's words."""
    if isinstance(e, ConnectorError):
        return e
    if isinstance(e, smtplib.SMTPAuthenticationError):
        if 400 <= e.smtp_code < 500:
            return ConnectorError("busy", "the mail server asks to try again later")
        return ConnectorError(
            "refused",
            "the mail server refuses the user name or the password",
            step="sign_in",
        )
    if isinstance(e, ssl.SSLCertVerificationError):
        return ConnectorError(
            "unreachable",
            "the certificate of the mail server isn't trusted",
            step="certificate",
        )
    if isinstance(e, ssl.SSLError):
        return ConnectorError(
            "unreachable",
            "no encrypted connection to the mail server; is it the right port?",
            step="encryption",
        )
    if isinstance(e, TimeoutError):
        return ConnectorError(
            "unreachable", "the mail server didn't answer in time", step="address"
        )
    # Before OSError, which they are as well: these had a connection.
    if isinstance(e, (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected)):
        return ConnectorError(
            "unreachable", "the mail server can't be reached", step="answer"
        )
    if isinstance(e, OSError):
        return ConnectorError(
            "unreachable", "the mail server can't be reached", step=steps.of(e)
        )
    return ConnectorError("bad_answer", "the mail server answered something unexpected")


class Smtp:
    def __init__(self, access: dict, *, transport=None):
        """transport: for the systems of the tests that speak HTTP; not used."""
        at = urlsplit(access["endpoint"])
        try:
            port = at.port
        except ValueError:
            port = None
        if at.scheme not in ("smtp", "smtps") or not at.hostname or port not in PORTS:
            raise ConnectorError(
                "invalid", f"the port must be one of {', '.join(map(str, PORTS))}"
            )
        self._host, self._port = at.hostname, port
        self._at_once_encrypted = at.scheme == "smtps"
        self._user = access.get("user") or ""
        self._password = access.get("api_key") or ""
        self._tls = tls(access.get("ca"))
        self._turns = asyncio.Semaphore(AT_ONCE)

    async def close(self) -> None:
        pass  # there is a connection only as long as it is used

    def _connected(self) -> smtplib.SMTP:
        if self._at_once_encrypted:
            server = smtplib.SMTP_SSL(
                self._host, self._port, timeout=TIMEOUT, context=self._tls
            )
        else:
            server = smtplib.SMTP(self._host, self._port, timeout=TIMEOUT)
        try:
            server.ehlo_or_helo_if_needed()
            if not self._at_once_encrypted:
                if not server.has_extn("starttls"):
                    raise ConnectorError(
                        "refused",
                        "the mail server offers no encrypted connection",
                        step="encryption",
                    )
                server.starttls(context=self._tls)
                server.ehlo()
            if self._user:
                try:
                    server.login(self._user, self._password)
                except smtplib.SMTPNotSupportedError:
                    raise ConnectorError(
                        "refused",
                        "the mail server takes no user name on this port",
                        step="sign_in",
                    ) from None
            return server
        except BaseException:
            server.close()
            raise

    @staticmethod
    def _bye(server: smtplib.SMTP) -> None:
        try:
            server.quit()
        except (OSError, smtplib.SMTPException):
            server.close()

    async def _in_a_thread(self, work, *args):
        try:
            async with asyncio.timeout(WAIT_FOR_A_TURN):
                await self._turns.acquire()
        except TimeoutError:
            raise ConnectorError(
                "busy", "too many mails at a time", retry_after=5
            ) from None
        try:
            return await asyncio.to_thread(work, *args)
        finally:
            self._turns.release()

    # ─── What the gateway asks ───
    def _test(self) -> dict:
        try:
            self._bye(self._connected())
        except Exception as e:
            raise _why(e) from None
        return {"version": "", "capabilities": {}}

    async def test(self) -> dict:
        return await self._in_a_thread(self._test)

    async def call(self, name: str, args: dict) -> dict:
        raise ConnectorError("not_allowed", "a mail server can't be asked")

    def _one(self, server: smtplib.SMTP, message: EmailMessage, sender: str) -> str:
        """Send one. Raises when the connection is of no use any more and the
        mail has certainly not been taken."""
        code, _ = server.mail(sender)
        if code != 250:
            server.rset()
            if code >= 500:
                raise ConnectorError(
                    "refused",
                    "the mail server refuses the address of the sender",
                    step="rights",
                )
            return "later"
        code, _ = server.rcpt(message["To"].addresses[0].addr_spec)
        if code not in (250, 251):
            server.rset()
            return "refused" if code >= 500 else "later"
        try:
            code, _ = server.data(message.as_bytes())
        except smtplib.SMTPDataError as e:  # it didn't want the text: nothing sent
            server.rset()
            return "refused" if e.smtp_code >= 500 else "later"
        except (OSError, smtplib.SMTPException):
            return "unknown"
        if code == 250:
            return "sent"
        return "refused" if code >= 500 else "later"

    def _send(self, mails: list[tuple[str, EmailMessage]], sender: str) -> dict:
        began = time.monotonic()
        said = {mail_id: "later" for mail_id, _ in mails}
        try:
            server = self._connected()
        except Exception as e:
            raise _why(e) from None
        try:
            for mail_id, message in mails:
                if time.monotonic() - began > PATIENCE:
                    break
                said[mail_id] = self._one(server, message, sender)
                if said[mail_id] == "unknown":
                    break  # there is no connection any more
        except Exception as e:
            why = _why(e)
            if all(s == "later" for s in said.values()):
                raise why from None
        finally:
            self._bye(server)
        return said

    async def send(self, mails: list, sender: str, sender_name: str) -> dict:
        """{id: sent, refused, later or unknown}. Raises when not one was sent."""
        if not isinstance(mails, list) or not 1 <= len(mails) <= MOST:
            raise ConnectorError("invalid", f"1 to {MOST} mails at a time")
        said, ready = {}, []
        for mail in mails:
            if not isinstance(mail, dict) or not isinstance(mail.get("id"), str):
                raise ConnectorError("invalid", "every mail needs an id")
            try:
                ready.append((mail["id"], written(mail, sender, sender_name)))
            except ConnectorError:
                said[mail["id"]] = "refused"  # an address that no server takes
        if ready:
            said |= await self._in_a_thread(self._send, ready, sender)
        return said
