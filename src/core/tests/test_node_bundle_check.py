"""scripts/check-node-bundle.py finds the libraries that a Node bundle lacks.

A program that needs a library the computer doesn't have doesn't start, and
says little about why. The build therefore reads, from the program files, which
libraries they need. These tests write the smallest Windows and macOS files
that name some libraries, and run the check on them as the build does, with a
Python that has no other packages.
"""

import struct
import subprocess
import sys

import pytest

from conftest import REPO

SCRIPT = REPO / "scripts" / "check-node-bundle.py"


def windows_file(needs=(), needs_later=(), bits=64):
    """A Windows program that names the DLLs it needs: at once, or when it
    first uses them (delay imports)."""
    start = 0x1000  # where the only section is in memory; 0x400 in the file
    names, address = b"", {}
    for dll in (*needs, *needs_later):
        address[dll] = start + len(names)
        names += dll.encode() + b"\0"
    at_once = b"".join(struct.pack("<5I", 0, 0, 0, address[d], 0) for d in needs)
    later = b"".join(
        struct.pack("<8I", 1, address[d], 0, 0, 0, 0, 0, 0) for d in needs_later
    )
    tables = [(0, 0)] * 16
    body = names
    for number, lines, end in ((1, at_once, 20), (13, later, 32)):
        if lines:
            tables[number] = (start + len(body), len(lines) + end)
            body += lines + b"\0" * end
    kind, size = {32: (0x10B, 96), 64: (0x20B, 112)}[bits]
    options = struct.pack("<H", kind).ljust(size - 4, b"\0") + struct.pack("<I", 16)
    options += b"".join(struct.pack("<2I", *t) for t in tables)
    head = b"PE\0\0" + struct.pack("<2H3I2H", 0, 1, 0, 0, 0, len(options), 0)
    section = b".rdata\0\0" + struct.pack("<4I", len(body), start, len(body), 0x400)
    dos = b"MZ".ljust(0x3C, b"\0") + struct.pack("<I", 0x40)
    return (dos + head + options + section.ljust(40, b"\0")).ljust(0x400, b"\0") + body


def mac_file(needs=(), may_lack=(), oldest=(13, 0)):
    """A macOS library that names the libraries it needs or may do without,
    and the oldest macOS it runs on."""
    commands = [struct.pack("<6I", 0x32, 24, 1, oldest[0] << 16 | oldest[1] << 8, 0, 0)]
    for kind, names in ((0xC, needs), (0x80000018, may_lack)):
        for name in names:
            text = name.encode() + b"\0"
            text += b"\0" * (-len(text) % 8)
            commands.append(
                struct.pack("<6I", kind, 24 + len(text), 24, 0, 0, 0) + text
            )
    body = b"".join(commands)
    return (
        b"\xcf\xfa\xed\xfe"
        + struct.pack("<7I", 0, 0, 6, len(commands), len(body), 0, 0)
        + body
    )


def mac_file_for_two_processors(first, second):
    at = 0x1000
    lines = struct.pack(">5I", 7, 3, at, len(first), 12)
    lines += struct.pack(">5I", 12, 0, 2 * at, len(second), 12)
    head = b"\xca\xfe\xba\xbe" + struct.pack(">I", 2) + lines
    return head.ljust(at, b"\0") + first.ljust(at, b"\0") + second


@pytest.fixture
def check(tmp_path):
    def run(bundle, files):
        folder = tmp_path / bundle
        folder.mkdir()
        for name, data in files.items():
            (folder / name).write_bytes(data)
        # -I -S: this Python finds no installed packages.
        r = subprocess.run(
            [sys.executable, "-I", "-S", str(SCRIPT), str(folder)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert r.stderr == ""
        return r.returncode, r.stdout

    return run


@pytest.mark.parametrize("bits", [32, 64])
def test_windows_libraries_that_are_there(check, bits):
    engine = windows_file(["KERNEL32.dll", "Llama.dll"], ["MSVCP140.dll"], bits)
    library = windows_file(
        ["api-ms-win-crt-heap-l1-1-0.dll", "vcruntime140.dll"], (), bits
    )
    runtime = windows_file(["ntdll.dll"], (), bits)
    code, out = check(
        "win-x64",
        {
            "llama-server.exe": engine,
            "llama.dll": library,
            "msvcp140.dll": runtime,
            "vcruntime140.dll": runtime,
            "VERSION": b"1.0.0\n",
        },
    )
    assert (code, out) == (0, "== win-x64: OK\n")


@pytest.mark.parametrize("bits", [32, 64])
def test_windows_libraries_that_are_missing(check, bits):
    engine = windows_file(["kernel32.dll", "vcruntime140.dll"], ["msvcp140.dll"], bits)
    code, out = check("win-x64", {"llama-server.exe": engine})
    assert code == 1
    assert "llama-server.exe needs vcruntime140.dll" in out
    assert "llama-server.exe needs msvcp140.dll" in out
    assert "kernel32" not in out


def test_the_wireguard_libraries_need_only_windows(check):
    """What tunnel.dll and the signed wireguard.dll name."""
    code, out = check(
        "win-x64",
        {
            "tunnel.dll": windows_file(["KERNEL32.dll", "msvcrt.dll"]),
            "wireguard.dll": windows_file(["ntdll.dll", "KERNEL32.dll", "NCI.dll"]),
        },
    )
    assert (code, out) == (0, "== win-x64: OK\n")


def test_a_graphics_driver_is_noted(check):
    plugin = windows_file(["kernel32.dll", "vulkan-1.dll"])
    code, out = check("win-x64", {"ggml-vulkan.dll": plugin})
    assert code == 0 and "note: ggml-vulkan.dll -> vulkan-1.dll" in out


@pytest.mark.parametrize(
    "data",
    [
        b"<html>Not found</html>",
        b"",
        windows_file(["kernel32.dll"])[:0x90],
        windows_file(["kernel32.dll"])[:0x404],
    ],
    ids=["a web page", "empty", "cut off in its head", "cut off in its tables"],
)
def test_a_windows_library_that_is_none_fails_the_build(check, data):
    code, out = check("win-x64", {"llama.dll": data})
    assert code == 1 and "ERROR: llama.dll can't be read" in out


def test_mac_libraries_that_are_there(check):
    code, out = check(
        "mac-arm64",
        {
            "llama-server": mac_file(
                ["/usr/lib/libSystem.B.dylib", "@rpath/libllama.dylib"],
                may_lack=["/opt/somewhere/libextra.dylib"],
                oldest=(13, 3),
            ),
            "libllama.dylib": mac_file(
                ["/System/Library/Frameworks/Metal.framework/Metal"]
            ),
            "VERSION": b"1.0.0\n",
        },
    )
    assert code == 0 and "mac-arm64: OK" in out


def test_mac_libraries_that_are_missing(check):
    code, out = check(
        "mac-arm64",
        {
            "llama-server": mac_file(
                ["@rpath/libllama.dylib", "/opt/homebrew/lib/libomp.dylib"]
            )
        },
    )
    assert code == 1
    assert "llama-server needs @rpath/libllama.dylib" in out
    assert "llama-server needs /opt/homebrew/lib/libomp.dylib" in out


def test_a_mac_file_that_needs_a_newer_macos(check):
    code, out = check("mac-arm64", {"llama-server": mac_file(oldest=(14, 0))})
    assert code == 1 and "llama-server needs macOS 14.0" in out


def test_a_mac_file_for_two_processors_is_checked_for_both(check):
    both = mac_file_for_two_processors(
        mac_file(["/usr/lib/libSystem.B.dylib"]), mac_file(["@rpath/libomp.dylib"])
    )
    code, out = check("mac-arm64", {"llama-server": both})
    assert code == 1 and "llama-server needs @rpath/libomp.dylib" in out


def test_a_mac_file_that_is_cut_off_fails_the_build(check):
    whole = mac_file(["/usr/lib/libSystem.B.dylib"])
    code, out = check("mac-arm64", {"llama-server": whole[:40]})
    assert code == 1 and "ERROR: llama-server can't be read" in out
