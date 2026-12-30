#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/lib/unpack-backup.py
# PURPOSE:
#   Looks at every part of a backup before restore.sh changes anything. A backup
#   is only files and folders below one folder nettrades-backup-*, with the names
#   that backup.sh gives them. Anything else, a file that ends too early, or more
#   than the disk can hold, is refused, and the message says what it was.
#
# USAGE:
#   unpack-backup.py unpack FOLDER < backup.tar.gz
#       Unpacks the backup into FOLDER. Each entry is checked before it is
#       written; the files are readable only by their owner. Prints the path.
#   unpack-backup.py check BACKUP
#       Reads each archive inside an unpacked backup (volumes/*.tar.gz and
#       config/bind-*.tar.gz) to its end. Prints one line for each volume:
#       <name> TAB <bytes when unpacked> TAB <entries>.
#
#   Ends with 1 and one sentence on standard error when something isn't right.
#
# Python 3.9 or later, without packages.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import gzip
import os
import re
import shutil
import sys
import tarfile
import zlib
from pathlib import Path, PurePosixPath

# What backup.sh puts into a backup, of this and of the earlier formats.
KNOWN = re.compile(
    r"format|metadata\.txt"
    r"|postgres|postgres/[\w.-]+\.sql"
    r"|volumes|volumes/[A-Za-z0-9][\w.-]*\.tar\.gz"
    r"|vault|vault/openbao\.snap"
    r"|config|config/(\.env|docker-compose\.yaml|models-manifest\.tsv|bind-[\w.-]+\.tar\.gz)"
)
NAME = re.compile(r"nettrades-backup-[\w.-]+")
MOST_PARTS = 1000
LEAVE_FREE = 1024**3  # for the system, on the disk that takes it


class Refused(Exception):
    pass


def size(number):
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if number < 1000 or unit == "TB":
            return f"{number:.0f} {unit}"
        number /= 1000


def inside(name):
    """The path of an entry below the archive's own folder."""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\0" in name:
        raise Refused(f"an entry that leads out of it: {name!r}")
    return path


def to_the_end(whole):
    """tarfile stops at its own end mark. gzip compares its checksum after it."""
    while whole.read(1024 * 1024):
        pass


def unpack(stream, folder):
    root, parts, left = None, 0, shutil.disk_usage(folder).free - LEAVE_FREE
    with gzip.open(stream) as whole, tarfile.open(fileobj=whole, mode="r|") as archive:
        for entry in archive:
            path = inside(entry.name)
            root = root or path.parts[0]
            below = "/".join(path.parts[1:])
            if path.parts[0] != root or not NAME.fullmatch(root):
                raise Refused(f"something that isn't part of a backup: {entry.name!r}")
            if below and not KNOWN.fullmatch(below):
                raise Refused(f"something that isn't part of a backup: {entry.name!r}")
            parts += 1
            if parts > MOST_PARTS:
                raise Refused(f"more than {MOST_PARTS} parts")
            here = folder / path
            if entry.isdir():
                here.mkdir(mode=0o700, parents=True, exist_ok=True)
                continue
            if not entry.isreg():
                raise Refused(f"an entry that is neither file nor folder: {below!r}")
            left -= entry.size
            if left < 0:
                raise Refused(
                    f"more than the disk of {folder} can hold. Free some space, or"
                    " name a folder on a bigger disk with TMPDIR"
                )
            here.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # "x": no entry replaces an earlier one.
            with open(here, "xb") as out:
                shutil.copyfileobj(archive.extractfile(entry), out, 1024 * 1024)
            here.chmod(0o600)
        to_the_end(whole)
    if not root:
        raise Refused("nothing in it")
    return folder / root


def look(file):
    """(bytes, entries) of an archive of data, read to its end."""
    total = entries = 0
    links = set()
    with gzip.open(file) as whole, tarfile.open(fileobj=whole, mode="r|") as archive:
        for entry in archive:
            path = inside(entry.name)
            if entry.isdev():
                raise Refused(f"a device: {entry.name!r}")
            if any(str(above) in links for above in path.parents):
                raise Refused(f"a file behind a link: {entry.name!r}")
            if entry.issym():
                links.add(str(path))
            if path.parts:
                entries += 1
            total += entry.size
            archive.members = []  # a volume can have millions of files
        to_the_end(whole)
    return total, entries


def check(backup):
    for file in sorted(backup.glob("volumes/*.tar.gz")):
        try:
            total, entries = look(file)
        except (Refused, *BROKEN) as e:
            raise Refused(f"{file.name}: {e}") from None
        print(f"{file.name[: -len('.tar.gz')]}\t{total}\t{entries}")
    for file in sorted(backup.glob("config/bind-*.tar.gz")):
        try:
            look(file)
        except (Refused, *BROKEN) as e:
            raise Refused(f"{file.name}: {e}") from None


BROKEN = (tarfile.TarError, EOFError, OSError, zlib.error)


def main():
    what, folder = sys.argv[1], Path(sys.argv[2])
    os.umask(0o077)
    try:
        if what == "unpack":
            print(unpack(sys.stdin.buffer, folder))
        elif what == "check":
            check(folder)
        else:
            raise SystemExit("unpack or check")
    except Refused as e:
        print(f"The backup has {e}.", file=sys.stderr)
        return 1
    except BROKEN as e:
        print(f"The backup is damaged or incomplete: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
