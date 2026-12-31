# =============================================================================
# FILE: src/core/audit_chain.py
# PURPOSE:
#   Makes the record of changes (audit.py) one that shows when it was changed,
#   and that can be handed over (#621, ADR-038).
#
#   THE CHAIN. Each change puts itself on a list in its own transaction
#   (migration 0048); nobody waits for anybody. The job audit.chain takes the
#   list once a minute and makes blocks of it. A block has the checksum of each
#   of its records and that of the block before it. So nobody can change, remove
#   or add a record without changing every block that came later.
#
#   CHECKPOINTS. Whoever controls the database could still write all blocks
#   anew. So once an hour the last checksum is signed with a key that never
#   leaves OpenBao, and is kept there under a name that this service can write
#   once and can't change or delete. An export holds them too.
#
#   THE CHECK. The job audit.check runs once a day: it goes through the whole
#   chain, compares it with the checkpoints of the last days and with the last
#   one of each month, and compares the records with their checksums, those
#   first that it hasn't looked at for the longest time. What it finds is told
#   to administrators and auditors by name.
#
#   A backup that was restored is older than the last checkpoints. That is a
#   finding too, because nothing here can tell why records are gone. An
#   administrator explains it, with a reason; the explanation becomes part of
#   the record.
#
#   What a checksum is made of is written at record_sum(), digest_of() and
#   block_sum(). scripts/check-audit-export.py does the same without this
#   service. Neither may change for what is in the chain already.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import logging
from itertools import groupby
from typing import Any, AsyncIterator, Optional

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import inference_providers
import jobs
import notifications

_logger = logging.getLogger(__name__)

CHAIN, CHECK = "audit.chain", "audit.check"
KEY = "nettrades-audit"  # of the checkpoints, in OpenBao's Transit engine
BLOCK = 1000  # records
PORTION = 5000  # records in one transaction
RECORDS_PER_CHECK = 2_000_000  # compared in one check; the rest in the next ones
MOST_FINDINGS = 1000
KEEP_CHECKS = 400
CHECKPOINT_DAYS = 40  # of which all checkpoints are compared; else one a month
START = bytes(32)  # what the first block has in place of an earlier one
_LOCK = "SELECT pg_advisory_xact_lock(hashtextextended('nettrades_audit_chain', 0))"

# Months are dropped while nobody compares records with their checksums. Taken
# before anything else in a transaction.
_MONTHS = "(hashtextextended('nettrades_audit_months', 0))"
DROPPING = "SELECT pg_advisory_xact_lock" + _MONTHS
_COMPARING = "SELECT pg_advisory_xact_lock_shared" + _MONTHS

# The parts whose months are dropped after some time (retention.py).
MONTHLY = {
    "nettrades_file_change": "file",
    "nettrades_review_change": "review",
    "nettrades_conversation_change": "conversation",
}


class AuditProblem(Exception):
    """Base class; the message is safe to show."""


class NoVault(AuditProblem):
    """OpenBao isn't set up or can't be reached (503)."""


class Invalid(AuditProblem):
    """A value is not valid (422)."""


# -----------------------------------------------------------------------------
# Checksums
# -----------------------------------------------------------------------------
def _utc(at: dt.datetime) -> str:
    return at.astimezone(dt.timezone.utc).isoformat(timespec="microseconds")


def canonical(value: Any) -> bytes:
    """One way to write a value: the names in order, no spaces, UTF-8."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8", "surrogatepass")


def as_said(row: dict) -> dict:
    """A record as it goes into its checksum and into an export."""
    named = ("domain", "id", "action", "target", "detail", "changed_by")
    return {k: row[k] for k in named} | {"changed_at": _utc(row["changed_at"])}


def record_sum(row: dict) -> bytes:
    return hashlib.sha256(canonical(as_said(row))).digest()


def digest_of(ids: list[int], sums: bytes) -> bytes:
    """Of a block's records: each ID as 8 bytes, followed by its checksum."""
    h = hashlib.sha256()
    for i, one in enumerate(ids):
        h.update(one.to_bytes(8, "big"))
        h.update(sums[32 * i : 32 * i + 32])
    return h.digest()


def head_of(block: dict) -> dict:
    """What a block says without its lists."""
    return {
        "number": block["number"],
        "domain": block["domain"],
        "month": block["month"].isoformat(),
        "records": block["records"],
        "made_at": _utc(block["made_at"]),
        "digest": bytes(block["digest"]).hex(),
    }


def block_sum(before: bytes, block: dict) -> bytes:
    return hashlib.sha256(before + canonical(head_of(block))).digest()


# -----------------------------------------------------------------------------
# Making the chain
# -----------------------------------------------------------------------------
_RECORDS = (
    "SELECT domain, id, action, target, detail, changed_by, changed_at"
    " FROM nettrades_audit WHERE domain = '{domain}' AND id = ANY(%s) ORDER BY id"
)


async def _records(cur, domain: str, ids: list[int]) -> list[dict]:
    """The records with these IDs. The part is in the text of the question, so
    that PostgreSQL reads only its table; it comes from our own tables."""
    assert domain.replace("_", "").isalnum()
    await cur.execute(_RECORDS.format(domain=domain), (ids,), prepare=False)
    return await cur.fetchall()


def _month(row: dict) -> dt.date:
    return row["changed_at"].astimezone(dt.timezone.utc).date().replace(day=1)


async def _portion(cur) -> int:
    """Put a portion of what waits into the chain. Returns how many waited."""
    await cur.execute(_LOCK)  # one after the other, whoever does it
    await cur.execute(
        "SELECT domain, id FROM nettrades_audit_waiting WHERE since < 'infinity'"
        " ORDER BY since, domain, id LIMIT %s",
        (PORTION,),
    )
    waiting = sorted((r["domain"], r["id"]) for r in await cur.fetchall())
    if not waiting:
        return 0
    await cur.execute(
        "SELECT number, sum FROM nettrades_audit_block ORDER BY number DESC LIMIT 1"
    )
    last = await cur.fetchone() or {"number": 0, "sum": START}
    number, before = last["number"], bytes(last["sum"])
    made_at = dt.datetime.now(dt.timezone.utc)
    for domain, group in groupby(waiting, key=lambda w: w[0]):
        found = await _records(cur, domain, [i for _, i in group])
        found.sort(key=lambda r: (_month(r), r["id"]))
        for month, of_month in groupby(found, key=_month):
            rows = list(of_month)
            for i in range(0, len(rows), BLOCK):
                part = rows[i : i + BLOCK]
                ids = [r["id"] for r in part]
                sums = b"".join(record_sum(r) for r in part)
                number += 1
                block = {
                    "number": number,
                    "domain": domain,
                    "month": month,
                    "records": len(part),
                    "made_at": made_at,
                    "digest": digest_of(ids, sums),
                }
                before = block_sum(before, block)
                await cur.execute(
                    "INSERT INTO nettrades_audit_block (number, domain, month,"
                    " records, made_at, ids, sums, low, high, digest, sum)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (number, domain, month, len(part), made_at, ids, sums)
                    + (ids[0], ids[-1], block["digest"], before),
                )
        # What isn't there any more stays on the list, and the check says so.
        await cur.execute(
            "DELETE FROM nettrades_audit_waiting WHERE domain = %s AND id = ANY(%s)",
            (domain, [r["id"] for r in found]),
        )
        gone = {i for d, i in waiting if d == domain} - {r["id"] for r in found}
        if gone:
            await cur.execute(
                "UPDATE nettrades_audit_waiting SET since = 'infinity'"
                " WHERE domain = %s AND id = ANY(%s)",
                (domain, list(gone)),
            )
    return len(waiting)


async def extend(pool) -> None:
    """Put everything that waits into the chain, in short transactions."""
    while True:
        async with pool.connection() as conn, conn.transaction():
            done = await _portion(conn.cursor(row_factory=dict_row))
        if done < PORTION:
            return


async def _record(cur, action: str, target: str, detail: dict, by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_audit_change (action, target, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (action, target, Jsonb(detail), by),
    )


async def months_dropped(cur, table: str, parts: list[str]) -> None:
    """Called by retention.py in the transaction that dropped them. The blocks
    keep their checksums. So the chain can be checked, and the record says that
    these months were dropped and not removed."""
    domain = MONTHLY.get(table)
    if domain is None or not parts:
        return
    months = [f"{p[-7:].replace('_', '-')}-01" for p in parts]
    await cur.execute(
        "UPDATE nettrades_audit_block SET ids = NULL, sums = NULL"
        " WHERE domain = %s AND month = ANY(%s::date[]) AND ids IS NOT NULL",
        (domain, months),
    )
    await _record(cur, "drop_months", domain, {"months": months}, "system")


# -----------------------------------------------------------------------------
# Checkpoints
# -----------------------------------------------------------------------------
class Vault(inference_providers.OpenBaoCredentialStore):
    """transit/nettrades-audit signs and its private part never leaves.
    secret/nettrades-audit/<name> may be created and read, not changed.
    agent_packages.py signs with a key of its own in the same way."""

    async def _said(self, method: str, path: str, ok=(200,), **kw):
        try:
            r = await self._call(method, path, **kw)
            if r.status_code not in ok:
                raise NoVault(f"OpenBao refused (HTTP {r.status_code})")
            return r.status_code, (r.json() if r.content else {}).get("data") or {}
        except (inference_providers.CredentialStoreError, ValueError) as e:
            raise NoVault(str(e)) from None

    async def sign(self, text: bytes, key: str = KEY) -> str:
        body = {"input": base64.b64encode(text).decode()}
        _, data = await self._said("POST", f"/v1/transit/sign/{key}", json=body)
        return data["signature"]

    async def public_keys(self, key: str = KEY) -> dict[str, str]:
        """By version, as base64 of the 32 bytes of Ed25519."""
        _, data = await self._said("GET", f"/v1/transit/keys/{key}")
        return {str(v): k["public_key"] for v, k in data["keys"].items()}

    async def keep(self, name: str, checkpoint: dict) -> bool:
        """False: there is one with this name."""
        status, _ = await self._said(
            "POST",
            f"/v1/{self._mount}/data/{KEY}/{name}",
            ok=(200, 204, 400, 403),
            json={"data": checkpoint, "options": {"cas": 0}},
        )
        if status in (200, 204):
            return True
        if await self.read(name) is None:
            raise NoVault("OpenBao doesn't take the checkpoint")
        return False

    async def names(self) -> list[str]:
        """The oldest first."""
        status, data = await self._said(
            "LIST", f"/v1/{self._mount}/metadata/{KEY}", ok=(200, 404)
        )
        return sorted(data["keys"]) if status == 200 else []

    async def read(self, name: str) -> Optional[dict]:
        status, data = await self._said(
            "GET", f"/v1/{self._mount}/data/{KEY}/{name}", ok=(200, 404)
        )
        return data["data"] if status == 200 else None


_vault: Optional[Vault] = None


def configure(vault: Optional[Vault]) -> None:
    global _vault
    _vault = vault


def configure_from(env) -> None:
    configure(Vault.from_env(env))


def signed_text(checkpoint: dict) -> bytes:
    return canonical({k: v for k, v in checkpoint.items() if k != "signature"})


def signed_by(text: bytes, signature: str, public_keys: dict[str, str]) -> bool:
    """signature: vault:v<version>:<base64>"""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        _, version, value = signature.split(":")
        key = base64.b64decode(public_keys[version.removeprefix("v")])
        Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(value), text)
        return True
    except (InvalidSignature, KeyError, ValueError, AttributeError):
        return False


async def checkpoint(pool, vault: Vault, *, now: Optional[dt.datetime] = None) -> None:
    """Sign the last checksum and keep it, once an hour, when it has moved."""
    now = now or dt.datetime.now(dt.timezone.utc)
    name = now.strftime("%Y-%m-%dT%HZ")
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT b.number, b.sum, t.tenant_id FROM nettrades_audit_block b"
            " CROSS JOIN nettrades_tenant t ORDER BY b.number DESC LIMIT 1"
        )
        head = await cur.fetchone()
    names = await vault.names()
    if head is None or (names and names[-1] >= name):
        return
    if names:
        last = await vault.read(names[-1])
        if last and last.get("sum") == bytes(head["sum"]).hex():
            return
    one = {
        "tenant": head["tenant_id"],
        "number": head["number"],
        "sum": bytes(head["sum"]).hex(),
        "at": _utc(now),
    }
    one["signature"] = await vault.sign(signed_text(one))
    await vault.keep(name, one)


@jobs.job(
    CHAIN,
    "Puts changes into the chain of the record, and signs it once an hour",
    every=60,
    timeout=3600,
)
async def _chain(work: jobs.Work) -> None:
    await extend(work.pool)
    if _vault is not None:
        try:
            await checkpoint(work.pool, _vault)
        except NoVault as e:
            raise jobs.JobFailed(f"no checkpoint of the record: {e}") from None


# -----------------------------------------------------------------------------
# Checking it
# -----------------------------------------------------------------------------
class _Check:
    """One check. A finding is {"what", "name", ...}; what and name are what it
    is known by when somebody explains it."""

    def __init__(self, pool, vault: Optional[Vault], explained: dict):
        self.pool, self.vault = pool, vault
        self.known = set(explained)  # and what was said already
        self.findings: list[dict] = []
        self.blocks = self.records = self.checkpoints = 0

    def say(self, what: str, name: str, **more) -> None:
        if (what, name) in self.known or len(self.findings) >= MOST_FINDINGS:
            return
        self.known.add((what, name))
        self.findings.append({"what": what, "name": name} | more)

    async def chain(self, wanted: dict[int, list[tuple[str, str]]]) -> None:
        """Every block follows from the one before it. wanted: the checkpoints
        by the number of their block."""
        number, before = 0, START
        while True:
            async with self.pool.connection() as conn:
                cur = conn.cursor(row_factory=dict_row)
                await cur.execute(
                    "SELECT number, domain, month, records, made_at, digest, sum"
                    " FROM nettrades_audit_block WHERE number > %s"
                    " ORDER BY number LIMIT 5000",
                    (number,),
                )
                found = await cur.fetchall()
            for block in found:
                if block["number"] != number + 1:
                    self.say("blocks_missing", f"{number + 1}-{block['number'] - 1}")
                elif block_sum(before, block) != bytes(block["sum"]):
                    self.say("block_changed", str(block["number"]))
                number, before = block["number"], bytes(block["sum"])
                for name, value in wanted.pop(number, ()):
                    if value != before.hex():
                        self.say("checkpoint", name)
                self.blocks += 1
            if len(found) < 5000:
                break
        for lost in wanted.values():
            for name, _ in lost:  # the chain is shorter than it was
                self.say("checkpoint", name)

    async def signed(self, tenant: str) -> dict:
        """The checkpoints of the last days and the last one of each month, each
        with a right signature. Whoever writes a record anew changes the sums of
        all later blocks, so at least one of these doesn't fit any more. Which
        ones are looked at doesn't depend on what the database says."""
        wanted: dict[int, list] = {}
        if self.vault is None:
            return wanted
        names = await self.vault.names()
        last = {n[:7]: n for n in names}
        now = dt.datetime.now(dt.timezone.utc)
        since = (now - dt.timedelta(days=CHECKPOINT_DAYS)).strftime("%Y-%m-%d")
        keys = await self.vault.public_keys() if names else {}
        for name in names:
            if name < since and last[name[:7]] != name:
                continue
            one = await self.vault.read(name)
            self.checkpoints += 1
            if (
                one is None
                or one.get("tenant") != tenant
                or not signed_by(signed_text(one), one.get("signature", ""), keys)
            ):
                self.say("checkpoint_unsigned", name)
                continue
            wanted.setdefault(one["number"], []).append((name, one["sum"]))
        return wanted

    async def _block(self, cur, block: dict) -> None:
        ids, sums = block["ids"], bytes(block["sums"])
        domain, number = block["domain"], block["number"]
        if (
            len(ids) * 32 != len(sums)
            or len(ids) != block["records"]
            or digest_of(ids, sums) != bytes(block["digest"])
        ):
            self.say("block_changed", str(number))
            return
        found = {r["id"]: r for r in await _records(cur, domain, ids)}
        for i, one in enumerate(ids):
            row = found.get(one)
            if row is None:
                self.say("removed", f"{domain}/{one}", block=number)
            elif record_sum(row) != sums[32 * i : 32 * i + 32]:
                self.say("changed", f"{domain}/{one}", block=number)
        self.records += len(ids)

    async def compare(self) -> None:
        """The records with their checksums, the longest unchecked first."""
        began = dt.datetime.now(dt.timezone.utc)
        while self.records < RECORDS_PER_CHECK:
            async with self.pool.connection() as conn, conn.transaction():
                cur = conn.cursor(row_factory=dict_row)
                await cur.execute(_COMPARING)
                await cur.execute(
                    "SELECT number, domain, records, ids, sums, digest"
                    " FROM nettrades_audit_block WHERE ids IS NOT NULL"
                    " AND (checked_at IS NULL OR checked_at < %s)"
                    " ORDER BY checked_at NULLS FIRST, number LIMIT 20",
                    (began,),
                )
                found = await cur.fetchall()
                for block in found:
                    await self._block(cur, block)
                await cur.execute(
                    "UPDATE nettrades_audit_block SET checked_at = now()"
                    " WHERE number = ANY(%s)",
                    ([b["number"] for b in found],),
                )
            if not found:
                return

    async def dropped(self) -> None:
        """Blocks without their lists: only of months that the record says were
        dropped."""
        async with self.pool.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(
                "SELECT DISTINCT b.domain, b.month FROM nettrades_audit_block b"
                " WHERE b.ids IS NULL AND NOT EXISTS ("
                "  SELECT 1 FROM nettrades_audit_change c"
                "   WHERE c.action = 'drop_months' AND c.target = b.domain"
                "     AND c.detail->'months' ? b.month::text)"
            )
            for row in await cur.fetchall():
                self.say("month_removed", f"{row['domain']}/{row['month']}")

    async def added(self) -> None:
        """Records that are neither in a block nor on the list."""
        async with self.pool.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute("SELECT DISTINCT domain FROM nettrades_audit_block")
            domains = [r["domain"] for r in await cur.fetchall()]
            await cur.execute(
                "SELECT domain, id FROM nettrades_audit_waiting"
                " WHERE since = 'infinity' ORDER BY domain, id LIMIT %s",
                (MOST_FINDINGS,),
            )
            for row in await cur.fetchall():
                self.say("removed", f"{row['domain']}/{row['id']}")
        for domain in domains:
            after: Optional[int] = -1
            while after is not None:
                async with self.pool.connection() as conn, conn.transaction():
                    cur = conn.cursor(row_factory=dict_row)
                    after = await self._added_to(cur, domain, after)

    async def _added_to(self, cur, domain: str, after: int) -> Optional[int]:
        """The records with the next IDs. Returns the last of them."""
        assert domain.replace("_", "").isalnum()
        await cur.execute(_COMPARING)
        await cur.execute(
            f"SELECT id FROM nettrades_audit WHERE domain = '{domain}'"
            " AND id > %s ORDER BY id LIMIT 10000",
            (after,),
            prepare=False,
        )
        ids = [r["id"] for r in await cur.fetchall()]
        if not ids:
            return None
        await cur.execute(
            "SELECT i AS id FROM unnest(%(ids)s::bigint[]) AS i"
            " EXCEPT SELECT unnest(b.ids) FROM nettrades_audit_block b"
            "  WHERE b.domain = %(domain)s AND b.high >= %(low)s"
            "    AND b.low <= %(high)s"
            " EXCEPT SELECT w.id FROM nettrades_audit_waiting w"
            "  WHERE w.domain = %(domain)s AND w.id BETWEEN %(low)s AND %(high)s",
            {"ids": ids, "domain": domain, "low": ids[0], "high": ids[-1]},
        )
        for row in await cur.fetchall():
            self.say("added", f"{domain}/{row['id']}")
        return ids[-1]


async def _explained(cur) -> dict[tuple, dict]:
    """The findings that somebody has explained, with who did it and why."""
    await cur.execute(
        "SELECT detail, changed_by, changed_at FROM nettrades_audit_change"
        " WHERE action = 'explain' ORDER BY id"
    )
    return {
        tuple(f): {
            "reason": r["detail"]["reason"],
            "by": r["changed_by"],
            "at": _utc(r["changed_at"]),
        }
        for r in await cur.fetchall()
        for f in r["detail"]["findings"]
    }


async def check(pool) -> dict:
    """Go through the record. Returns what was checked and what was found."""
    began = dt.datetime.now(dt.timezone.utc)
    await extend(pool)
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        last = await _last(cur)
        explained = await _explained(cur)
        await cur.execute("SELECT tenant_id FROM nettrades_tenant")
        tenant = (await cur.fetchone() or {}).get("tenant_id", "")
    one = _Check(pool, _vault, explained)
    await one.chain(await one.signed(tenant))
    await one.dropped()
    await one.compare()
    await one.added()
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "INSERT INTO nettrades_audit_check (started_at, blocks, records,"
            " checkpoints, findings) VALUES (%s, %s, %s, %s, %s)",
            (began, one.blocks, one.records, one.checkpoints, Jsonb(one.findings)),
        )
        await cur.execute(
            "DELETE FROM nettrades_audit_check WHERE id <= (SELECT max(id)"
            " FROM nettrades_audit_check) - %s",
            (KEEP_CHECKS,),
        )
        known = {(f["what"], f["name"]) for f in (last or {}).get("findings", ())}
        if any((f["what"], f["name"]) not in known for f in one.findings):
            await notifications.notify(
                cur,
                kind="security",
                severity="critical",
                title="The record of changes isn't as it was written",
                body=f"The check found {len(one.findings)} differences. An"
                " administrator can see them under Changes, and explain them, for"
                " example when a backup was restored.",
                link="/admin?tab=changes",
                roles=["admin", "auditor"],
            )
    return await status(pool)


@jobs.job(
    CHECK,
    "Checks that nothing was changed in the record of changes",
    every=24 * 3600,
    timeout=6 * 3600,
    quiet=True,
)
async def _check_daily(work: jobs.Work) -> None:
    try:
        await check(work.pool)
    except NoVault as e:
        raise jobs.JobFailed(f"the checkpoints can't be read: {e}") from None


# -----------------------------------------------------------------------------
# For the screen
# -----------------------------------------------------------------------------
async def _last(cur) -> Optional[dict]:
    await cur.execute(
        "SELECT id, started_at, finished_at, blocks, records, checkpoints, findings"
        " FROM nettrades_audit_check ORDER BY id DESC LIMIT 1"
    )
    return await cur.fetchone()


async def status(pool) -> dict:
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        last = await _last(cur)
        await cur.execute(
            "SELECT state FROM nettrades_job_run WHERE job = %s"
            " AND state IN ('queued', 'running') LIMIT 1",
            (CHECK,),
        )
        running = await cur.fetchone() is not None
        await cur.execute(
            "SELECT number, made_at FROM nettrades_audit_block"
            " ORDER BY number DESC LIMIT 1"
        )
        head = await cur.fetchone()
        await cur.execute(
            "SELECT checked_at FROM nettrades_audit_block WHERE ids IS NOT NULL"
            " ORDER BY checked_at NULLS FIRST, number LIMIT 1"
        )
        oldest = await cur.fetchone()
    return {
        "check": last,
        "running": running,
        # Every record was compared since then; null: there are new ones.
        "compared_since": oldest["checked_at"] if oldest else None,
        "blocks": head["number"] if head else 0,
        "checkpoints_on": _vault is not None,
    }


async def explain(pool, reason: Any, *, changed_by: str) -> dict:
    """What the last check found has a reason, such as a restored backup. It
    isn't reported again; the reason is part of the record."""
    reason = reason.strip() if isinstance(reason, str) else ""
    if not 5 <= len(reason) <= 1000:
        raise Invalid("say why, in 5 to 1000 characters")
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(_LOCK)
        last = await _last(cur)
        if not last or not last["findings"]:
            raise Invalid("there is nothing to explain")
        found = [[f["what"], f["name"]] for f in last["findings"]]
        await _record(
            cur, "explain", "record", {"reason": reason, "findings": found}, changed_by
        )
        await cur.execute(
            "UPDATE nettrades_audit_check SET findings = '[]' WHERE id = %s",
            (last["id"],),
        )
    return await status(pool)


# -----------------------------------------------------------------------------
# Handing it over
# -----------------------------------------------------------------------------
async def export(
    pool,
    *,
    since: dt.datetime,
    until: dt.datetime,
    domain: Optional[str],
    about: Optional[str],
    made_by: str,
) -> AsyncIterator[bytes]:
    """The record of a period as lines of JSON, signed at the end:

      {"nettrades_audit": 1, "tenant", "since", "until", "domain", "about", ...}
      {"block": {...}, "sum", "ids", "sums"}   the lists only of the months and
                                                the part asked for; "missing":
                                                IDs that aren't there any more
      {"record": {...}}                        those of the block above
      {"checkpoint": {...}}                    and "explained", when it is
      {"end": {"lines", "records", "sha256"}, "signature"}

    about: only what a person did, or what was done to that person or thing. Of
    the others there is only the checksum. So the reader sees how many were left
    out, and that none was removed in secret."""
    if since >= until:
        raise Invalid("since must be before until")
    vault = _vault
    if vault is None:
        raise NoVault("OpenBao isn't set up on this server")
    await extend(pool)
    keys = await vault.public_keys()
    names = await vault.names()
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        # Who has taken which part of it along belongs in the record.
        asked = {"since": _utc(since), "until": _utc(until)}
        asked |= {"domain": domain, "about": about}
        await _record(cur, "export", "record", asked, made_by)
        await cur.execute("SELECT tenant_id FROM nettrades_tenant")
        tenant = (await cur.fetchone())["tenant_id"]
        explained = await _explained(cur)
    head = {"nettrades_audit": 1, "tenant": tenant, "made_by": made_by}
    head |= {"made_at": _utc(dt.datetime.now(dt.timezone.utc)), "public_keys": keys}
    return _lines(pool, vault, head | asked, since, until, names, explained)


async def _lines(pool, vault, head, since, until, names, explained):
    whole, lines, records = hashlib.sha256(), 0, 0

    def line(value: dict) -> bytes:
        nonlocal lines
        text = canonical(value) + b"\n"
        whole.update(text)
        lines += 1
        return text

    yield line(head)
    first = since.astimezone(dt.timezone.utc).date().replace(day=1)
    last = until.astimezone(dt.timezone.utc).date()
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT coalesce(min(number), 1) - 1 AS n FROM nettrades_audit_block"
            " WHERE month >= %s",
            (first,),
        )
        number = start = (await cur.fetchone())["n"]
    while True:
        # A connection for each step: a slow reader doesn't keep one.
        async with pool.connection() as conn, conn.transaction():
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(_COMPARING)
            await cur.execute(
                "SELECT number, domain, month, records, made_at, ids, sums, digest, sum"
                " FROM nettrades_audit_block WHERE number > %s ORDER BY number LIMIT 20",
                (number,),
            )
            blocks = await cur.fetchall()
            chosen, missing = {}, {}
            for b in blocks:
                if (
                    b["ids"] is not None
                    and first <= b["month"] <= last
                    and head["domain"] in (None, b["domain"])
                ):
                    there = await _records(cur, b["domain"], b["ids"])
                    missing[b["number"]] = sorted(
                        set(b["ids"]) - {r["id"] for r in there}
                    )
                    chosen[b["number"]] = [
                        r
                        for r in there
                        if since <= r["changed_at"] < until
                        and head["about"] in (None, r["changed_by"], r["target"])
                    ]
        for b in blocks:
            said = {"block": head_of(b), "sum": bytes(b["sum"]).hex()}
            rows = chosen.get(b["number"])
            if rows is not None:
                sums = bytes(b["sums"]).hex()
                said["ids"] = b["ids"]
                said["sums"] = [sums[i : i + 64] for i in range(0, len(sums), 64)]
                if missing[b["number"]]:
                    said["missing"] = missing[b["number"]]
            yield line(said)
            for r in rows or ():
                records += 1
                yield line({"record": as_said(r)})
            number = b["number"]
        if len(blocks) < 20:
            break
    for name in names:
        one = await vault.read(name)
        if one and one["number"] > start:
            why = explained.get(("checkpoint", name))
            yield line({"checkpoint": one} | ({"explained": why} if why else {}))
    end = {"lines": lines, "records": records, "sha256": whole.hexdigest()}
    signature = await vault.sign(canonical(end))
    yield canonical({"end": end, "signature": signature}) + b"\n"
