# =============================================================================
# FILE: src/core/recovery_kit.py
# PURPOSE:
#   The recovery kit (issue #235): one passphrase-encrypted file with what a
#   Coordinator needs, besides its backup, to start again on a new computer:
#   deploy/docker/secrets/ (the OpenBao unseal files and service token, the
#   NODE TLS folders) and deploy/docker/.env. scripts/recovery-kit.sh runs
#   this module in the Coordinator's image; restore.sh --recovery-kit opens
#   a kit before the services start.
#
#   File format (all integers big-endian):
#     MAGIC               b"NTKIT1\n"
#     header length       4 bytes
#     header              JSON: format, kdf (scrypt n, r, p, salt), nonce,
#                         created_at, members (the top-level names, such as
#                         "secrets" and ".env"). Nothing secret.
#     ciphertext          AES-256-GCM of a tar of the members, with
#                         MAGIC + length + header as associated data, so a
#                         changed header is refused like changed contents.
#
#   The key is scrypt(passphrase), n = 2**17 by default (about 128 MiB and
#   under a second). Opening checks the header's scrypt costs against fixed
#   limits before deriving anything.
#
#   Opening decrypts and checks every entry before it writes anything:
#   only regular files and folders, under one of the header's members, with
#   no absolute path and no "..". Files are written 0600 and folders 0700.
#   The current files can be kept under a suffix (keep_suffix).
#
#   Command line (passphrases come from a file, never from the command line
#   or the environment):
#     python recovery_kit.py create --root DIR --member secrets --member .env
#                                   --out KIT --passphrase-file FILE
#     python recovery_kit.py open --kit KIT --root DIR --passphrase-file FILE
#                                 [--keep-suffix .pre-restore-TIME]
#     python recovery_kit.py check --kit KIT --passphrase-file FILE
#     python recovery_kit.py info --kit KIT
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import argparse
import base64
import datetime
import io
import json
import os
import shutil
import struct
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"NTKIT1\n"
FORMAT = 1
MIN_PASSPHRASE = 12

DEFAULT_N = 2**17
# Limits a header may ask for. A header is authenticated only after the
# key is derived, so its costs are checked first.
_N_RANGE = (2**14, 2**20)
_R_RANGE = (8, 16)
_P_RANGE = (1, 4)

# The kit holds key files and .env: anything near this size is not a kit.
MAX_KIT_BYTES = 64 * 1024 * 1024
_MAX_HEADER = 4096


class KitError(Exception):
    """A kit that can't be made or opened; the message says why."""


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"), validate=True)


def _derive(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(
        passphrase.encode("utf-8")
    )


def _check_member_name(m: str) -> None:
    if not m or "/" in m or m in (".", ".."):
        raise KitError(f"a member must be one name in the root folder, not {m!r}")


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------
def _pack(root: Path, members: list[str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for m in members:
            top = root / m
            if not top.exists():
                raise KitError(f"{top} does not exist")
            paths = [top] + (sorted(top.rglob("*")) if top.is_dir() else [])
            for p in paths:
                rel = str(p.relative_to(root))
                if p.is_symlink():
                    raise KitError(f"{p} is a link: a kit holds files only")
                if p.is_dir():
                    ti = tarfile.TarInfo(rel)
                    ti.type, ti.mode = tarfile.DIRTYPE, 0o700
                    tar.addfile(ti)
                elif p.is_file():
                    data = p.read_bytes()
                    ti = tarfile.TarInfo(rel)
                    ti.size, ti.mode = len(data), 0o600
                    tar.addfile(ti, io.BytesIO(data))
                else:
                    raise KitError(f"{p} is not a file or folder")
    return buf.getvalue()


def _seal(plain: bytes, members: list[str], out: Path, passphrase: str, n: int):
    """Encrypt plain (a tar of members) into out, readable by its owner only."""
    if len(passphrase) < MIN_PASSPHRASE:
        raise KitError(f"the passphrase must be at least {MIN_PASSPHRASE} characters")
    salt, nonce = os.urandom(16), os.urandom(12)
    r, p = 8, 1
    header = {
        "format": FORMAT,
        "kdf": {"name": "scrypt", "n": n, "r": r, "p": p, "salt": _b64(salt)},
        "cipher": "AES-256-GCM",
        "nonce": _b64(nonce),
        "created_at": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "members": members,
    }
    hbytes = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    prefix = MAGIC + struct.pack(">I", len(hbytes)) + hbytes
    key = _derive(passphrase, salt, n, r, p)
    sealed = prefix + AESGCM(key).encrypt(nonce, plain, prefix)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=out.parent, prefix=".kit-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(sealed)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, out)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def create(root, members: list[str], out, passphrase: str, n: int = DEFAULT_N):
    """Write a kit of root's members (folders or files) to out."""
    for m in members:
        _check_member_name(m)
    if len(passphrase) < MIN_PASSPHRASE:
        raise KitError(f"the passphrase must be at least {MIN_PASSPHRASE} characters")
    _seal(_pack(Path(root), members), members, Path(out), passphrase, n)


# ---------------------------------------------------------------------------
# Open
# ---------------------------------------------------------------------------
def _read(kit: Path) -> tuple[bytes, dict, bytes]:
    """(prefix, header, ciphertext) of a kit; KitError if it is not one."""
    kit = Path(kit)
    if kit.stat().st_size > MAX_KIT_BYTES:
        raise KitError(f"{kit} is too large to be a recovery kit")
    data = kit.read_bytes()
    if not data.startswith(MAGIC) or len(data) < len(MAGIC) + 4:
        raise KitError(f"{kit} is not a NETTRADES recovery kit")
    (hlen,) = struct.unpack(">I", data[len(MAGIC) : len(MAGIC) + 4])
    start = len(MAGIC) + 4
    if hlen > _MAX_HEADER or start + hlen > len(data):
        raise KitError(f"{kit} is damaged (header)")
    try:
        header = json.loads(data[start : start + hlen])
    except ValueError:
        raise KitError(f"{kit} is damaged (header)") from None
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise KitError(f"{kit} has a format this version can't read")
    return data[: start + hlen], header, data[start + hlen :]


def info(kit) -> dict:
    """The kit's header: when it was made and how it is protected."""
    return _read(Path(kit))[1]


def _decrypt(kit: Path, passphrase: str) -> tuple[dict, bytes]:
    prefix, header, ct = _read(kit)
    try:
        kdf = header["kdf"]
        n, r, p = int(kdf["n"]), int(kdf["r"]), int(kdf["p"])
        salt, nonce = _unb64(kdf["salt"]), _unb64(header["nonce"])
        members = list(header["members"])
    except (KeyError, TypeError, ValueError):
        raise KitError(f"{kit} is damaged (header)") from None
    if kdf.get("name") != "scrypt" or not (
        _N_RANGE[0] <= n <= _N_RANGE[1]
        and n & (n - 1) == 0
        and _R_RANGE[0] <= r <= _R_RANGE[1]
        and _P_RANGE[0] <= p <= _P_RANGE[1]
    ):
        raise KitError(f"{kit}: key derivation settings are outside the limits")
    if len(salt) != 16 or len(nonce) != 12:
        raise KitError(f"{kit} is damaged (header)")
    for m in members:
        _check_member_name(m)
    try:
        plain = AESGCM(_derive(passphrase, salt, n, r, p)).decrypt(nonce, ct, prefix)
    except InvalidTag:
        raise KitError(
            "the passphrase is wrong, or the kit was changed or is incomplete"
        ) from None
    return header, plain


def _entries(plain: bytes, members: list[str]) -> list[tuple[tarfile.TarInfo, bytes]]:
    """Every entry, checked, with its data; KitError on any unsafe one."""
    out = []
    try:
        with tarfile.open(fileobj=io.BytesIO(plain), mode="r:") as tar:
            for ti in tar.getmembers():
                path = PurePosixPath(ti.name)
                if path.is_absolute() or ".." in path.parts or not path.parts:
                    raise KitError(f"the kit has an unsafe entry: {ti.name!r}")
                if path.parts[0] not in members:
                    raise KitError(
                        f"the kit has an entry outside its members: {ti.name!r}"
                    )
                if ti.isdir():
                    out.append((ti, b""))
                elif ti.isfile():
                    f = tar.extractfile(ti)
                    out.append((ti, f.read() if f else b""))
                else:
                    raise KitError(
                        f"the kit has an entry that is not a file: {ti.name!r}"
                    )
    except tarfile.TarError as e:
        raise KitError(f"the kit's contents are damaged: {e}") from None
    return out


def check(kit, passphrase: str) -> list[str]:
    """Decrypt the kit and check every entry, writing nothing; return the
    members it holds. KitError says what is wrong."""
    header, plain = _decrypt(Path(kit), passphrase)
    members = list(header["members"])
    _entries(plain, members)
    return members


def open_kit(
    kit, root, passphrase: str, keep_suffix: Optional[str] = None
) -> list[str]:
    """Restore the kit's members into root and return their names.

    Everything is decrypted and checked first, then written to a new folder
    inside root, then moved into place: a refused kit writes nothing. With
    keep_suffix, a member already in root is renamed to name + keep_suffix;
    without it, it is replaced.
    """
    root = Path(root)
    header, plain = _decrypt(Path(kit), passphrase)
    members = list(header["members"])
    entries = _entries(plain, members)
    stage = Path(tempfile.mkdtemp(dir=root, prefix=".kit-open-"))
    try:
        os.chmod(stage, 0o700)
        for ti, data in entries:
            dest = stage / ti.name
            if ti.isdir():
                dest.mkdir(parents=True, exist_ok=True)
                os.chmod(dest, 0o700)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
        for d in stage.rglob("*"):
            if d.is_dir():
                os.chmod(d, 0o700)
        restored = []
        for m in members:
            src = stage / m
            if not src.exists():
                continue
            dest = root / m
            if dest.exists() or dest.is_symlink():
                if keep_suffix:
                    kept = root / (m + keep_suffix)
                    if kept.exists():
                        raise KitError(f"{kept} already exists")
                    dest.rename(kept)
                elif dest.is_dir() and not dest.is_symlink():
                    shutil.rmtree(dest)
                else:
                    dest.unlink()
            src.rename(dest)
            restored.append(m)
        return restored
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def _passphrase(path: str) -> str:
    text = Path(path).read_text(encoding="utf-8")
    return text[:-1] if text.endswith("\n") else text


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="recovery_kit.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="write a kit")
    c.add_argument("--root", required=True)
    c.add_argument("--member", action="append", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--passphrase-file", required=True)
    c.add_argument("--scrypt-n", type=int, default=DEFAULT_N)
    o = sub.add_parser("open", help="restore a kit's files")
    o.add_argument("--kit", required=True)
    o.add_argument("--root", required=True)
    o.add_argument("--passphrase-file", required=True)
    o.add_argument("--keep-suffix")
    k = sub.add_parser("check", help="decrypt and check a kit; write nothing")
    k.add_argument("--kit", required=True)
    k.add_argument("--passphrase-file", required=True)
    i = sub.add_parser("info", help="print a kit's header")
    i.add_argument("--kit", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "create":
            create(
                a.root, a.member, a.out, _passphrase(a.passphrase_file), n=a.scrypt_n
            )
            print(json.dumps({"event": "created", "kit": a.out, **info(a.out)}))
        elif a.cmd == "open":
            restored = open_kit(
                a.kit, a.root, _passphrase(a.passphrase_file), a.keep_suffix
            )
            print(json.dumps({"event": "opened", "restored": restored}))
        elif a.cmd == "check":
            members = check(a.kit, _passphrase(a.passphrase_file))
            print(json.dumps({"event": "checked", "members": members}))
        else:
            print(json.dumps(info(a.kit)))
    except (KitError, OSError) as e:
        print(f"recovery_kit: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
