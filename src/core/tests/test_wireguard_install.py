"""Installing the WireGuard tools installs no kernel.

The Linux kernel has had WireGuard built in since 5.6. On Ubuntu 22.04 and
Debian 12, the wireguard-tools package recommends "wireguard-modules", which
apt satisfies on a computer without a distribution kernel (WSL2, containers,
many virtual servers) by installing a whole kernel and boot loader. The
scripts therefore install the tools without apt's recommendations, and name
the one recommendation the tunnels do need: iptables.
"""

from __future__ import annotations

import re

import pytest

from conftest import REPO

# Installs the kernel module on purpose, and only when modprobe finds none.
NEEDS_THE_MODULE = "deploy/kubernetes/distributed-gpu/controller/deploy-controller.sh"

FILES = sorted(
    p.relative_to(REPO).as_posix()
    for root in ("scripts", "deploy", "docs", "launcher")
    for pattern in ("*.sh", "*.md")
    for p in (REPO / root).rglob(pattern)
    if "node_modules" not in p.parts
)
INSTALL = re.compile(r"\bapt(?:-get)?\s+(?:-\S+\s+)*install\b[^\n|&;]*")


def _wireguard_installs(path):
    text = (REPO / path).read_text(encoding="utf-8", errors="replace")
    # Join continued lines, so an install split over lines is read whole.
    text = text.replace("\\\n", " ")
    return [
        words
        for words in (m.group(0).split() for m in INSTALL.finditer(text))
        if {"wireguard", "wireguard-tools"} & set(words)
    ]


def test_the_scripts_and_docs_install_wireguard_somewhere():
    found = [f for f in FILES if _wireguard_installs(f)]
    assert "scripts/phase-system.sh" in found
    # A NODE has WireGuard in its own program and needs no tools (#101).
    assert not [f for f in found if "node" in f.rsplit("/", 1)[-1]]


@pytest.mark.parametrize("path", [f for f in FILES if _wireguard_installs(f)], ids=str)
def test_wireguard_is_installed_without_a_kernel(path):
    if path == NEEDS_THE_MODULE:
        return
    for words in _wireguard_installs(path):
        line = " ".join(words)
        assert "--no-install-recommends" in words, line
        # The "wireguard" package depends on the kernel module's package.
        assert "wireguard" not in words, line
        assert "wireguard-tools" in words and "iptables" in words, line
