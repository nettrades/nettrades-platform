# =============================================================================
# FILE: src/core/agent_packages.py
# PURPOSE:
#   An assistant as one signed file (#288, ADR-042), to keep, or to take to
#   another Coordinator. docs/developer/agent-studio.md shows what is in it.
#
#   WHAT THE FILE IS. A ZIP file with an Agent Plugin (agent-plugins.org): its
#   plugin.json, the instructions as a skill (agentskills.io), so that other
#   products can use them, and the folder ai.nettrades/ with what only NETTRADES
#   reads: the definition, what the assistant asks for, the checksums of all
#   files, and the signature. The documents of an assistant are never in it, nor
#   who built it.
#
#   THE SIGNATURE is made in OpenBao with the key nettrades-packages, which never
#   leaves it. The public key is in the file, so checking it needs no connection.
#   It says that nothing was changed since this key signed it. It doesn't say
#   whose key that is: a person compares its short form (fingerprint) with the
#   one that the sender sees.
#
#   A FILE FROM ELSEWHERE is only read in memory. It may hold the files named in
#   _PATHS and no other, uncompressed, and it must be byte for byte what write()
#   makes of them. So one changed byte is noticed wherever it is, and there is
#   nothing in a file that this module hasn't looked at.
#
#   What is written may not change for the same content: a file that somebody
#   kept has to open in every later release.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import audit_chain

KEY = "nettrades-packages"  # in OpenBao's Transit engine
FORMAT = 1
MAX_BYTES = 256 * 1024  # of a file; the longest instructions are 80 kB
PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json"

_OWN = "ai.nettrades/"
PLUGIN, DEFINITION = "plugin.json", _OWN + "assistant.json"
PERMISSIONS, SUMS = _OWN + "permissions.json", _OWN + "files.json"
SIGNATURE = _OWN + "signature.json"
_SKILL = re.compile(r"skills/[a-z0-9]+(?:-[a-z0-9]+)*/SKILL\.md")
_PATHS = {PLUGIN, DEFINITION, PERMISSIONS, SUMS, SIGNATURE}  # and one skill
# What is signed begins with this, so that a signature is good for nothing else.
_SIGNED = b"NETTRADES agent package\n"
_FIELDS = ("name", "about", "starters", "model")
# What an assistant can do today, and so what a file may ask for.
_ASKS_FOR = {"tools": [], "network": [], "changes": False, "memory": False}


class Invalid(ValueError):
    """The file can't be used. The message is safe to show."""


class NoKey(RuntimeError):
    """Nothing can be signed now."""


_vault: Optional[audit_chain.Vault] = None


def configure(vault: Optional[audit_chain.Vault]) -> None:
    global _vault
    _vault = vault


def configure_from(env) -> None:
    configure(audit_chain.Vault.from_env(env))


# -----------------------------------------------------------------------------
# The file
# -----------------------------------------------------------------------------
def _json(value: Any) -> bytes:
    text = json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False)
    return text.encode() + b"\n"


def write(files: dict[str, bytes]) -> bytes:
    """The ZIP file with these files: the same bytes for the same content, on
    every computer."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for path in sorted(files):
            one = zipfile.ZipInfo(path, (1980, 1, 1, 0, 0, 0))
            one.create_system, one.external_attr = 3, 0o644 << 16
            z.writestr(one, files[path])
    return out.getvalue()


def _read(data: bytes) -> dict[str, bytes]:
    if len(data) > MAX_BYTES:
        raise Invalid(f"the file is larger than {MAX_BYTES // 1024} kB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            found = z.infolist()
            names = [i.filename for i in found]
            skills = [n for n in names if _SKILL.fullmatch(n)]
            if len(skills) != 1 or sorted(names) != sorted(_PATHS | set(skills)):
                raise Invalid("this is not an assistant that NETTRADES saved")
            if any(i.compress_type != zipfile.ZIP_STORED for i in found):
                raise Invalid("this file was packed again: use the original")
            files = {i.filename: z.read(i) for i in found}
    except Invalid:
        raise
    except Exception:  # whatever the bytes of somebody else make of zipfile
        raise Invalid("this file is damaged, or it isn't an assistant") from None
    if write(files) != data:
        raise Invalid("this file was changed after it was saved")
    return files


def _object(files: dict[str, bytes], path: str) -> dict:
    try:
        value = json.loads(files[path])
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        raise Invalid(f"{path} in this file can't be read")
    return value


def fingerprint(public_key: bytes) -> str:
    """Its short form, for people to compare: eight groups of four letters."""
    short = hashlib.sha256(public_key).hexdigest()[:32].upper()
    return "-".join(short[i : i + 4] for i in range(0, 32, 4))


def _slug(name: str) -> str:
    """The name as Agent Plugins and Agent Skills allow it."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub("[^a-z0-9]+", "-", plain.lower()).strip("-")[:64].strip("-") or (
        "assistant"
    )


def _skill(name: str, about: str, instructions: str) -> bytes:
    # A text in quotation marks is the same in JSON and in YAML, but for signs
    # that can't be seen.
    text = "".join(c for c in about or f"Answers as {name}" if c.isprintable())
    text = json.dumps(text, ensure_ascii=False)
    return f"---\nname: {_slug(name)}\ndescription: {text}\n---\n\n{instructions}\n".encode()  # fmt: skip


def _instructions(skill: bytes) -> str:
    try:
        head, _, text = skill.decode().removeprefix("---\n").partition("\n---\n\n")
    except UnicodeDecodeError:
        head = text = ""
    if not head or not text.endswith("\n"):
        raise Invalid("the instructions in this file can't be read")
    return text[:-1]


# -----------------------------------------------------------------------------
# Saving one
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Saved:
    data: bytes
    name: str  # of the file
    key: str  # fingerprint of the key that signed it


def _content(assistant: dict) -> dict[str, bytes]:
    documents = assistant["documents"]
    which = "none"
    if documents is not None:
        which = "chosen" if documents.get("file_ids") else "all"
    slug = _slug(assistant["name"])
    plugin = {
        "$schema": PLUGIN_SCHEMA,
        "name": slug,
        "displayName": assistant["name"],
        "version": f"{assistant['version']}.0.0",
        "description": assistant["about"],
    }
    return {
        PLUGIN: _json(plugin),
        DEFINITION: _json({f: assistant[f] for f in _FIELDS} | {"format": FORMAT}),
        PERMISSIONS: _json(_ASKS_FOR | {"documents": which}),
        f"skills/{slug}/SKILL.md": _skill(
            assistant["name"], assistant["about"], assistant["instructions"]
        ),
    }


async def save(assistant: dict) -> Saved:
    """One version of an assistant (assistants.get) as a file."""
    # Its steps would be missing, and nobody would see that in the file.
    if assistant.get("workflow") is not None:
        raise Invalid("a workflow can't be saved as a file yet")
    if _vault is None:
        raise NoKey("this Coordinator has no key to sign a file with")
    files = _content(assistant)
    sums = {p: hashlib.sha256(d).hexdigest() for p, d in files.items()}
    files[SUMS] = _json({"sha256": sums})
    try:
        said = await _vault.sign(_SIGNED + files[SUMS], KEY)
        _, version, signature = said.split(":")
        key = (await _vault.public_keys(KEY))[version.removeprefix("v")]
    except (audit_chain.NoVault, KeyError, ValueError):
        raise NoKey("the key that signs a file can't be reached right now") from None
    files[SIGNATURE] = _json({"key": key, "signature": signature})
    data = write(files)
    open_(data)  # nobody is given a file that nobody can open
    name = f"{_slug(assistant['name'])}.nettrades.zip"
    return Saved(data, name, fingerprint(base64.b64decode(key)))


# -----------------------------------------------------------------------------
# Opening one
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Opened:
    definition: dict  # as assistants.create takes it, without documents
    documents: str  # which it answered from: none, all or chosen
    key: str  # fingerprint of the key that signed it
    public_key: str
    sha256: str  # of the whole file


def open_(data: bytes) -> Opened:
    """What is in a file, after everything in it was checked."""
    files = _read(data)
    signed = _object(files, SIGNATURE)
    try:
        key = base64.b64decode(signed["key"], validate=True)
        signature = base64.b64decode(signed["signature"], validate=True)
        public = Ed25519PublicKey.from_public_bytes(key)
        public.verify(signature, _SIGNED + files[SUMS])
    except (InvalidSignature, KeyError, TypeError, ValueError, binascii.Error):
        raise Invalid("the signature of this file is not valid") from None
    sums = {
        p: hashlib.sha256(d).hexdigest()
        for p, d in files.items()
        if p not in (SUMS, SIGNATURE)
    }
    if _object(files, SUMS) != {"sha256": sums}:
        raise Invalid("this file was changed after it was saved")
    kept = _object(files, DEFINITION)
    if kept.pop("format", None) != FORMAT or set(kept) != set(_FIELDS):
        raise Invalid("this file is from a newer NETTRADES: update this one first")
    asks = _object(files, PERMISSIONS)
    documents = asks.pop("documents", None)
    if asks != _ASKS_FOR or documents not in ("none", "all", "chosen"):
        raise Invalid("this assistant asks for more than assistants can do here")
    (skill,) = (d for p, d in files.items() if _SKILL.fullmatch(p))
    return Opened(
        kept | {"instructions": _instructions(skill)},
        documents,
        fingerprint(key),
        signed["key"],
        hashlib.sha256(data).hexdigest(),
    )


async def is_from_here(opened: Opened) -> Optional[bool]:
    """Whether this Coordinator signed it. None: that can't be said now."""
    if _vault is None:
        return None
    try:
        return opened.public_key in (await _vault.public_keys(KEY)).values()
    except (audit_chain.NoVault, KeyError):
        return None
