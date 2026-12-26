#!/usr/bin/env python3
"""Make the files of a Coordinator release (ADR-041, #11).

Writes into --out:

  nettrades-coordinator-VERSION.tar.gz  the Compose files, scripts and
                                        settings, and the updater itself
  coordinator-release.json              what belongs to the release: the
                                        bundle's checksum and every image by
                                        digest. scripts/sign-coordinator-
                                        release.sh signs it.
  coordinator-CHANNEL.json              what installations look at first: the
                                        newest release of each major version
                                        and how many percent of them get it
                                        now. Not signed, so the share can grow
                                        without a new signature.

An installation goes to a new major version only when its administrator approves
that (#602). So the list keeps the older major versions that still get
updates: give the published list with --list, and it is brought up to date.

The bundle holds files that git knows (from the commit, not from the folder)
and nothing that belongs to an installation. The same commit and the same
arguments give the same bytes.

The images that the Coordinator builds itself on a developer's computer are
named with --image SERVICE=NAME@sha256:DIGEST. The bundle's
docker-compose.release.yaml puts them in the place of the build.
"""

from __future__ import annotations

import argparse
import datetime
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
COMPOSE = "deploy/docker/docker-compose.yaml"
COMPOSE_GPU = "deploy/docker/docker-compose.gpu.yaml"
RELEASE_COMPOSE = "deploy/docker/docker-compose.release.yaml"
# What an installation needs. Python and web sources are in the images.
PATHS = ["deploy/docker", "deploy/systemd", "scripts", "LICENSE.txt"]
WITH_DIGEST = re.compile(r"[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}")
VERSION = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?")


def major(version: str) -> int:
    return int(version.split(".")[0])


def git(*args: str, repo: Path = REPO) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True
    ).stdout


def tracked(repo: Path = REPO) -> dict[str, tuple[int, bytes]]:
    """The files of the commit: name -> (mode, content)."""
    files = {}
    with tarfile.open(
        fileobj=io.BytesIO(git("archive", "HEAD", *PATHS, repo=repo))
    ) as tar:
        for member in tar:
            if member.issym() or member.islnk():
                raise SystemExit(f"{member.name} is a link; a bundle has only files")
            if member.isfile():
                mode = 0o755 if member.mode & 0o100 else 0o644
                files[member.name] = (mode, tar.extractfile(member).read())
    return files


def services(content: bytes) -> dict[str, dict]:
    return yaml.safe_load(content)["services"]


def default_image(image: str) -> str:
    """name:tag@digest of ${NAME:-name:tag@digest}."""
    return re.sub(r"^\$\{\w+:-(.*)\}$", r"\1", image)


def release_compose(built: dict[str, str]) -> bytes:
    lines = [
        "# The images of this release, in the place of a build on this computer.",
        "# Written by scripts/release/coordinator_release.py; an update replaces it.",
        "services:",
    ]
    for service, image in sorted(built.items()):
        lines += [f"  {service}:", f"    image: {image}", "    build: !reset null"]
    return ("\n".join(lines) + "\n").encode()


def make_bundle(files: dict[str, tuple[int, bytes]], when: int) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, (mode, content) in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.mode, info.size, info.mtime = mode, len(content), when
            tar.addfile(info, io.BytesIO(content))
    return gzip.compress(raw.getvalue(), 9, mtime=0)


def pairs(items: list[str], what: str) -> dict[str, str]:
    out = {}
    for item in items:
        name, sep, value = item.partition("=")
        if not sep or not name or not value or name in out:
            raise SystemExit(
                f"{what}: expected NAME=VALUE once for each name, got {item!r}"
            )
        out[name] = value
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", required=True)
    parser.add_argument("--channel", choices=["stable", "early"], default="stable")
    parser.add_argument("--security", action="store_true")
    parser.add_argument("--min-from-version", required=True)
    parser.add_argument(
        "--percent", type=int, choices=range(101), default=10, metavar="0-100"
    )
    parser.add_argument(
        "--disk-bytes", type=int, required=True, help="space for all images, unpacked"
    )
    parser.add_argument(
        "--image", action="append", default=[], metavar="SERVICE=NAME@sha256:DIGEST"
    )
    parser.add_argument("--updater", action="append", default=[], metavar="amd64=FILE")
    parser.add_argument("--published", help="ISO time; default: now")
    parser.add_argument(
        "--change",
        action="append",
        default=[],
        metavar="TEXT",
        help="what works differently, for the administrator who decides about a new major version",
    )
    parser.add_argument(
        "--list",
        type=Path,
        metavar="FILE",
        help="the published coordinator-CHANNEL.json, whose other major versions stay",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    for version in (args.version, args.min_from_version):
        if not VERSION.fullmatch(version):
            raise SystemExit(f"not a version: {version}")

    if major(args.min_from_version) != major(args.version) and not args.change:
        raise SystemExit("a new major version needs --change: what works differently")
    offers = {major(args.version): {"version": args.version, "percent": args.percent}}
    if args.list:
        for offer in json.loads(args.list.read_text())["releases"]:
            offers.setdefault(major(offer["version"]), offer)

    files = tracked()
    compose = services(files[COMPOSE][1])
    gpu = services(files[COMPOSE_GPU][1])

    built = pairs(args.image, "--image")
    needed = {name for name, service in compose.items() if "build" in service}
    if set(built) != needed:
        raise SystemExit(
            f"--image is needed for exactly these services: {', '.join(sorted(needed))}"
        )
    images = set(built.values())
    for service in [*compose.values(), *gpu.values()]:
        if "image" in service and "build" not in service:
            images.add(default_image(service["image"]))
    if bad := sorted(i for i in images if not WITH_DIGEST.fullmatch(i)):
        raise SystemExit(f"without a digest: {', '.join(bad)}")

    updaters = pairs(args.updater, "--updater")
    if set(updaters) != {"amd64", "arm64"}:
        raise SystemExit("--updater is needed for amd64 and arm64")
    for arch, path in updaters.items():
        files[f"bin/nettrades-updater-{arch}"] = (0o755, Path(path).read_bytes())
    files[RELEASE_COMPOSE] = (0o644, release_compose(built))
    files["VERSION"] = (0o644, f"{args.version}\n".encode())
    names = sorted([*files, "RELEASE-FILES"])
    files["RELEASE-FILES"] = (0o644, ("\n".join(names) + "\n").encode())

    when = int(git("log", "-1", "--format=%ct"))
    bundle = make_bundle(files, when)
    name = f"nettrades-coordinator-{args.version}.tar.gz"
    published = args.published or datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    manifest = {
        "format": 1,
        "version": args.version,
        "channel": args.channel,
        "published": published,
        "security": args.security,
        "min_from_version": args.min_from_version,
        "disk_bytes": args.disk_bytes,
        "bundle": {
            "name": name,
            "sha256": hashlib.sha256(bundle).hexdigest(),
            "size": len(bundle),
        },
        "images": sorted(images),
    }
    if args.change:
        manifest["changes"] = args.change
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / name).write_bytes(bundle)
    (args.out / "coordinator-release.json").write_text(
        json.dumps(manifest, indent=2) + "\n"
    )
    (args.out / f"coordinator-{args.channel}.json").write_text(
        json.dumps({"releases": [offers[m] for m in sorted(offers, reverse=True)]})
        + "\n"
    )
    print(
        f"{args.out}: version {args.version}, {len(files)} files, {len(images)} images",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
