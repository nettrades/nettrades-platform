#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/choose-model.py
# PURPOSE:
#   The model that a new Coordinator starts with (#618): the best one of our
#   catalogue (launcher/model-catalog.json) that this computer runs well. There
#   is one list for the Launcher and the installer, and one rule: the one of
#   launcher/first-run.js, which src/core/tests/test_choose_model.py compares
#   with this one on many computers.
#
#   WHAT IS DIFFERENT HERE. A Coordinator also runs the databases, the web pages
#   and more, so what they need is taken off before the rule counts: --reserve-ram
#   and --reserve-gpu in MiB, --reserve-disk in bytes.
#
#   Phase 1 asks it when .env names no model. A model that somebody chose stays.
#
# USAGE:   scripts/choose-model.py [--gpus MIB,MIB] [--ram MIB] [--disk BYTES]
#                                  [--reserve-ram MIB] [--reserve-gpu MIB]
#                                  [--reserve-disk BYTES]
#            Prints one line: its name for download-model.sh, its file, its size
#            in bytes. What it looked at goes to standard error.
#            --gpus   the memory of the graphics cards that Docker can use; none
#                     without it
#            --ram, --disk   instead of what this computer has
#          scripts/choose-model.py --size NAME
#            The size of a model of the catalogue, or nothing.
#
# Python 3.9 or later.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import argparse
import json
import math
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE = ROOT / "launcher" / "model-catalog.json"
MIB = 1024 * 1024
# As in launcher/vram-admission.js, model-fit.js and first-run.js.
HEADROOM_MIB = 1024
RAM_FRACTION = 0.5
GPU_RESERVE_MIB = 1024
CPU_READ_LIMIT = 3 * 1024 * MIB  # bytes read for each word
DISK_KEPT = 1024 * MIB


def candidates():
    """The recommended models, from the simplest to the best."""
    models = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    return [m for m in models if m["recommended"] and m["sha256"]]


def choose(models, gpus, ram_mib, disk_bytes):
    """The model, and the memory that it may use, in MiB. The first of the list
    when nothing fits: the installation should have one that answers."""
    on_card = bool(gpus)
    if on_card:
        budget = max(0, sum(gpus) - GPU_RESERVE_MIB * len(gpus))
    else:
        budget = math.floor(ram_mib * RAM_FRACTION)

    def suits(m):
        size, table = m["approx_size_bytes"], m.get("table_bytes", 0)
        # On a graphics card, a lookup table stays in ordinary memory.
        apart = table if on_card else 0
        need = math.ceil((size - apart) / MIB) + HEADROOM_MIB
        reads = m.get("read_bytes") or size - table
        return (
            need <= budget
            and (on_card or reads <= CPU_READ_LIMIT)
            and apart <= ram_mib * MIB * RAM_FRACTION
        )

    fitting = [m for m in models if suits(m)] or models[:1]
    room = [m for m in fitting if m["approx_size_bytes"] + DISK_KEPT <= disk_bytes]
    return (room or fitting[:1])[-1], budget


def memory_mib():
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // MIB


def cards(text):
    return [int(float(part)) for part in text.replace("\n", ",").split(",") if part]


def main():
    parser = argparse.ArgumentParser(description="The model for this computer")
    parser.add_argument("--gpus", type=cards, default=[])
    parser.add_argument("--ram", type=int, default=None)
    parser.add_argument("--disk", type=int, default=None)
    parser.add_argument("--reserve-ram", type=int, default=0)
    parser.add_argument("--reserve-gpu", type=int, default=0)
    parser.add_argument("--reserve-disk", type=int, default=0)
    parser.add_argument("--size", metavar="NAME")
    args = parser.parse_args()
    if args.size:
        for m in json.loads(CATALOGUE.read_text(encoding="utf-8")):
            if m.get("docker") == args.size:
                print(m["approx_size_bytes"])
        return 0
    ram = memory_mib() if args.ram is None else args.ram
    disk = shutil.disk_usage(ROOT).free if args.disk is None else args.disk
    gpus = list(args.gpus)
    if gpus:
        gpus[0] = max(0, gpus[0] - args.reserve_gpu)
    model, budget = choose(
        candidates(), gpus, max(0, ram - args.reserve_ram), disk - args.reserve_disk
    )
    where = "on the graphics card" if gpus else "in ordinary memory"
    print(
        f"{model['name']} by {model['maker']}: the best of our models for this"
        f" computer, which has {budget / 1024:.1f} GB for it {where}.",
        file=sys.stderr,
    )
    print(model["docker"], model["filename"], model["approx_size_bytes"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
