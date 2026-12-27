#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/check-audit-export.py
# PURPOSE:
#   Checks a record of changes that was exported from a Coordinator (Changes,
#   Export; #621), on any computer and without the Coordinator:
#
#     python3 scripts/check-audit-export.py nettrades-changes-....jsonl
#
#   - the signature is that of the Coordinator's key;
#   - every record has the checksum that it had when it was written;
#   - every block follows from the one before it, up to the signed checkpoints;
#   - how many records of the period were left out of the file.
#
#   The file names the public key itself. To be sure that it is the key of the
#   Coordinator, compare the fingerprint with an earlier export or with what the
#   Coordinator's page shows. With --fingerprint this program does it.
#
#   Needs Python 3.9 or later and the package cryptography.
#   Exit code 0: everything is right. 1: it isn't. 2: it could not be checked.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
import argparse
import base64
import binascii
import hashlib
import json
import sys

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
except ImportError:
    print("This needs the Python package cryptography: pip install cryptography")
    sys.exit(2)


def canonical(value):
    """The one way in which a value is written before its checksum is made."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8", "surrogatepass")


def signed_by(text, signature, public_keys):
    try:
        _, version, value = signature.split(":")
        key = base64.b64decode(public_keys[version[1:]])
        Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(value), text)
        return True
    except (InvalidSignature, KeyError, ValueError, AttributeError, binascii.Error):
        return False


def fingerprint(public_keys):
    return hashlib.sha256(canonical(public_keys)).hexdigest()


class Checked:
    def __init__(self):
        self.problems, self.explained = [], []
        self.head = self.end = None
        self.records = self.left_out = self.checkpoints = 0
        self.sums = {}  # of the blocks, by their number
        self.expected = {}  # of the records of the last block that has any
        self.last = None  # the block before
        self.first_at = self.last_at = None

    def problem(self, text):
        if len(self.problems) < 100:
            self.problems.append(text)

    def block(self, line):
        head, total = line["block"], line["sum"]
        number = head["number"]
        self.left_out += len(self.expected)
        self.expected = {}
        if self.last is not None:
            before_number, before = self.last
            if number != before_number + 1:
                self.problem(f"block {before_number + 1} is missing")
            elif (
                hashlib.sha256(bytes.fromhex(before) + canonical(head)).hexdigest()
                != total
            ):
                self.problem(f"block {number} doesn't follow from the one before it")
        self.last = number, total
        self.sums[number] = total
        if "ids" in line:
            digest = hashlib.sha256()
            for one, value in zip(line["ids"], line["sums"]):
                digest.update(one.to_bytes(8, "big") + bytes.fromhex(value))
                self.expected[head["domain"], one] = value
            if (
                digest.hexdigest() != head["digest"]
                or len(line["ids"]) != len(line["sums"])
                or len(line["ids"]) != head["records"]
            ):
                self.problem(f"the list of block {number} was changed")
        for one in line.get("missing", ()):
            self.expected.pop((head["domain"], one), None)
            self.problem(f"the record {head['domain']}/{one} was removed")

    def record(self, record):
        name = f"{record['domain']}/{record['id']}"
        self.records += 1
        expected = self.expected.pop((record["domain"], record["id"]), None)
        if expected is None:
            self.problem(f"the record {name} isn't in its block")
        elif hashlib.sha256(canonical(record)).hexdigest() != expected:
            self.problem(f"the record {name} was changed")

    def checkpoint(self, one, explained):
        self.checkpoints += 1
        text = canonical({k: v for k, v in one.items() if k != "signature"})
        if not signed_by(text, one["signature"], self.head["public_keys"]):
            self.problem(f"the checkpoint of {one['at']} has no right signature")
        elif one["tenant"] != self.head["tenant"]:
            self.problem(f"the checkpoint of {one['at']} is of another Coordinator")
        elif self.sums.get(one["number"]) != one["sum"] and explained:
            self.explained.append(
                f"the record isn't what it was on {one['at']}. {explained['by']} on"
                f" {explained['at']}: {explained['reason']}"
            )
        elif self.sums.get(one["number"]) != one["sum"]:
            self.problem(f"the record isn't what it was on {one['at']}")
        else:
            self.last_at = one["at"]
            self.first_at = self.first_at or one["at"]


def check(lines):
    """lines: the file as bytes, line by line."""
    found, whole, count = Checked(), hashlib.sha256(), 0
    for raw in lines:
        if found.end is not None:
            found.problem("there is something after the end")
            break
        line = json.loads(raw)
        if count == 0:
            if line.get("nettrades_audit") != 1:
                raise ValueError("not an export of the record of changes")
            found.head = line
        elif "block" in line:
            found.block(line)
        elif "record" in line:
            found.record(line["record"])
        elif "checkpoint" in line:
            found.checkpoint(line["checkpoint"], line.get("explained"))
        elif "end" in line:
            found.left_out += len(found.expected)
            found.end = end = line["end"]
            if not signed_by(
                canonical(end), line.get("signature"), found.head["public_keys"]
            ):
                found.problem("the file has no right signature")
            if (end["lines"], end["records"], end["sha256"]) != (
                count,
                found.records,
                whole.hexdigest(),
            ):
                found.problem("the file was changed after it was signed")
            continue
        else:
            raise ValueError(f"line {count + 1} is unknown")
        whole.update(raw)
        count += 1
    if found.head is None:
        raise ValueError("the file is empty")
    if found.end is None:
        found.problem("the end of the file is missing")
    return found


def main():
    parser = argparse.ArgumentParser(
        description="Checks a record of changes that a Coordinator has exported."
    )
    parser.add_argument("file")
    parser.add_argument(
        "--fingerprint", help="the fingerprint that the Coordinator's key must have"
    )
    asked = parser.parse_args()
    try:
        with open(asked.file, "rb") as file:
            found = check(file)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"This file can't be checked: {e}")
        return 2
    head, own = found.head, fingerprint(found.head["public_keys"])
    print(f"Coordinator:   {head['tenant']}")
    print(f"Key:           {own}")
    print(f"Period:        {head['since']} to {head['until']}")
    for name, label in (("domain", "Only the part"), ("about", "Only about")):
        if head[name]:
            print(f"{label + ':':<15}{head[name]}")
    print(f"Records:       {found.records}")
    print(f"Not in here:   {found.left_out} others in the same blocks")
    if found.checkpoints:
        print(
            f"Checkpoints:   {found.checkpoints}, {found.first_at} to {found.last_at}"
        )
    else:
        print("Checkpoints:   none; the record since then isn't fixed by one yet")
    if asked.fingerprint and asked.fingerprint.strip().lower() != own:
        found.problem("it is signed with another key")
    for text in found.explained:
        print(f"Explained:     {text}")
    for text in found.problems:
        print(f"WRONG: {text}")
    print("Everything is right." if not found.problems else "This record isn't right.")
    return 1 if found.problems else 0


if __name__ == "__main__":
    sys.exit(main())
