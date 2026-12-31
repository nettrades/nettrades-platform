#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/release/coordinator_images.py
# PURPOSE:
#   Build and publish the images of a Coordinator release, and describe the
#   release (ADR-041, #11). .github/workflows/coordinator-release.yml runs these
#   steps on GitHub; each of them also works on a developer's computer with a
#   registry of its own (docs/developer/coordinator-updates.md).
#
#     check                can this version be released? Before anything is built.
#
#     list                 the images to build, as JSON: one for each `build` in
#                          docker-compose.yaml. Services with the same build
#                          share an image.
#     build NAME           builds one image for one kind of processor and
#                          publishes it without a name, so nobody gets half a
#                          release. Writes NAME-ARCH.json into --out.
#     join                 puts the parts for all kinds of processor together
#                          under the version's name, and writes images.json: the
#                          image of each service, by digest.
#     describe             makes the files of the release with
#                          coordinator_release.py, from images.json and
#                          release.json.
#
#   release.json says about the next release what a person has to decide. It is
#   changed in the same pull request as the version:
#
#     version              must be the one that is released, so nobody forgets
#                          to look at the rest
#     min_from_version     the oldest version that can be updated to it
#     security             true: installations wait 7 days at most
#     disk_gigabytes       the space for all images, unpacked
#     changes              for a new major version: what works differently, one
#                          sentence each. The administrator reads them before
#                          approving it.
#
#   Every image has a list of its parts (SBOM) and says from which commit it was
#   built (provenance). What an installation trusts is the signature over the
#   digests, which a maintainer makes afterwards (sign-coordinator-release.sh).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import coordinator_release
import yaml

REPO = coordinator_release.REPO
FACTS = Path(__file__).with_name("release.json")
KEY = REPO / "nettrades-updater/internal/updater/key.go"
ARCHES = ("amd64", "arm64")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_EXPECTED = {
    "version": str,
    "min_from_version": str,
    "security": bool,
    "disk_gigabytes": int,
    "changes": list,
}


def images(compose: Path = REPO / coordinator_release.COMPOSE) -> list[dict]:
    """The images that docker-compose.yaml builds: name, folder and Dockerfile
    from the top of the repository, and the services that run it."""
    found: dict[tuple[str, str], dict] = {}
    folder = compose.parent
    for service, about in yaml.safe_load(compose.read_text())["services"].items():
        if "build" not in about:
            continue
        build = about["build"]
        build = {"context": build} if isinstance(build, str) else dict(build)
        context = (folder / build.pop("context")).resolve()
        file = context / build.pop("dockerfile", "Dockerfile")
        if build:  # a release must not differ from what people build themselves
            raise SystemExit(f"{service}: build has {sorted(build)}, unknown here")
        place = tuple(os.path.relpath(p, REPO) for p in (context, file))
        # The first service gives the image its name.
        image = found.setdefault(
            place, {"name": service, "context": place[0], "file": place[1]}
        )
        image.setdefault("services", []).append(service)
    return list(found.values())


def facts(version: str, file: Path = FACTS) -> dict:
    """What release.json says, checked."""
    said = json.loads(file.read_text())
    if set(said) != set(_EXPECTED):
        raise SystemExit(f"{file.name} must have exactly: {', '.join(_EXPECTED)}")
    for name, kind in _EXPECTED.items():
        if type(said[name]) is not kind:
            raise SystemExit(f"{file.name}: {name} must be a {kind.__name__}")
    if said["version"] != version:
        raise SystemExit(
            f"{file.name} is about {said['version']}, not {version}: look at each "
            "line of it, then change its version"
        )
    return said


def run(*command: str) -> str:
    """Runs a program and returns what it prints. Errors and progress, which
    Docker writes to the other output, go to the log."""
    return subprocess.run(command, check=True, cwd=REPO, stdout=-1, text=True).stdout


def build(name: str, arch: str, registry: str, out: Path) -> None:
    image = next((i for i in images() if i["name"] == name), None)
    if image is None:
        raise SystemExit(f"docker-compose.yaml builds no image named {name}")
    target = f"{registry}/{name}"
    with tempfile.TemporaryDirectory() as folder:
        about = Path(folder, "about.json")
        run(
            *("docker", "buildx", "build", "--platform", f"linux/{arch}"),
            *("--file", image["file"], "--metadata-file", str(about)),
            *("--sbom=true", "--provenance=mode=max", "--output"),
            f"type=image,name={target},push-by-digest=true,name-canonical=true,push=true",
            image["context"],
        )
        digest = json.loads(about.read_text())["containerimage.digest"]
    out.mkdir(parents=True, exist_ok=True)
    part = {"name": name, "arch": arch, "image": f"{target}@{digest}"}
    (out / f"{name}-{arch}.json").write_text(json.dumps(part) + "\n")
    print(part["image"])


def join(registry: str, version: str, out: Path, arches=ARCHES) -> dict[str, str]:
    """One name for each image, whatever the processor."""
    done = {}
    for image in images():
        name = image["name"]
        parts = []
        for arch in arches:
            file = out / f"{name}-{arch}.json"
            if not file.is_file():
                raise SystemExit(f"{name} was not built for {arch}")
            parts.append(json.loads(file.read_text())["image"])
        tag = f"{registry}/{name}:{version}"
        run("docker", "buildx", "imagetools", "create", "--tag", tag, *parts)
        shown = run(
            *("docker", "buildx", "imagetools", "inspect", tag),
            *("--format", "{{.Manifest.Digest}}"),
        ).strip()
        if not DIGEST.fullmatch(shown):
            raise SystemExit(f"{tag} has no digest")
        for service in image["services"]:
            done[service] = f"{tag}@{shown}"
    (out / "images.json").write_text(json.dumps(done, indent=2) + "\n")
    return done


def needs_key() -> None:
    """Without the public key in it, an updater installs no release at all."""
    if re.search(r'^var signingPublicKey = ""$', KEY.read_text(), re.M):
        raise SystemExit(
            "the updater has no public key, so it would install no release at all. "
            "Make the keys with scripts/make-update-signing-key.sh and put the "
            "public half into nettrades-updater/internal/updater/key.go"
        )


def describe(
    version: str, out: Path, updaters: Path, listed: Path | None, percent: int
) -> None:
    """The files that a maintainer signs and publishes."""
    said = facts(version)
    needs_key()
    built = json.loads((out / "images.json").read_text())
    arguments = [
        *("--version", version, "--min-from-version", said["min_from_version"]),
        *("--disk-bytes", str(said["disk_gigabytes"] * 10**9)),
        *("--percent", str(percent)),
        *(["--security"] if said["security"] else []),
        *(a for change in said["changes"] for a in ("--change", change)),
        *(a for arch in ARCHES for a in ("--updater", f"{arch}={updaters / arch}")),
        *(a for s, i in built.items() for a in ("--image", f"{s}={i}")),
        *(["--list", str(listed)] if listed else []),
        *("--out", str(out / "release")),
    ]
    coordinator_release.main(arguments)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="The images of a Coordinator release.")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("list")
    check = steps.add_parser("check", help="can this version be released?")
    b = steps.add_parser("build")
    b.add_argument("name")
    b.add_argument("--arch", choices=ARCHES, required=True)
    j = steps.add_parser("join")
    j.add_argument("--arch", choices=ARCHES, action="append", help="default: all")
    d = steps.add_parser("describe")
    d.add_argument("--updaters", type=Path, required=True, help="folder: amd64, arm64")
    d.add_argument("--list", type=Path, help="the published coordinator-stable.json")
    d.add_argument("--percent", type=int, default=10, help="who gets it first")
    for step in (b, j):
        step.add_argument("--registry", required=True)
    for step in (check, j, d):
        step.add_argument("--version", required=True)
    for step in (b, j, d):
        step.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.step == "list":
        print(json.dumps(images()))
    elif args.step == "check":
        facts(args.version)
        needs_key()
    elif args.step == "build":
        build(args.name, args.arch, args.registry, args.out)
    elif args.step == "join":
        for service, image in join(
            args.registry, args.version, args.out, args.arch or ARCHES
        ).items():
            print(f"{service}: {image}")
    else:
        describe(args.version, args.out, args.updaters, args.list, args.percent)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"{error.cmd[0]} ended with {error.returncode}; see above")
