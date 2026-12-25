#!/usr/bin/env python3
"""
FILE: scripts/check-node-bundle.py
PURPOSE:
  Fails the build when a Node bundle (launcher/resources/node/<os>-<arch>)
  needs a shared library that is neither in the bundle nor part of a clean
  install of the supported OS. Found by testing (issue #70): the upstream
  Windows llama.cpp build needs the Visual C++ runtime, which a fresh
  Windows 10/11 does not have, and the upstream Linux arm64 build needs
  glibc 2.38, which Ubuntu 22.04 (Jetson) does not have.

  Checks:
    Windows  PE import and delay-import tables
    macOS    LC_LOAD_DYLIB (weak links allowed), minimum macOS
    Linux    DT_NEEDED and the highest GLIBC_ symbol version (readelf/objdump)

  The Windows and macOS tables are read here, so a bundle for any system can
  be checked on any other without installing a Python package first.

USAGE: check-node-bundle.py <bundle-dir> [<bundle-dir> ...]
"""

import glob
import os
import re
import struct
import subprocess
import sys

# Libraries guaranteed on every supported OS version. msvcrt.dll is the C
# library of Windows itself (tunnel.dll uses it), not the one that comes with
# Visual Studio; nci.dll names network adapters (wireguard.dll uses it).
WIN_SYSTEM = re.compile(
    r"^(kernel32|user32|advapi32|ws2_32|shell32|ole32|oleaut32|bcrypt|crypt32|ntdll|secur32|"
    r"winmm|shlwapi|gdi32|iphlpapi|dbghelp|powrprof|version|userenv|psapi|setupapi|cfgmgr32|"
    r"winhttp|wininet|rpcrt4|normaliz|dnsapi|mswsock|api-ms-win-.*|ucrtbase|msvcrt|nci)\.dll$",
    re.I,
)
# Optional: GPU driver components loaded only by optional backend plugins.
WIN_OPTIONAL = {
    "vulkan-1.dll": "Vulkan loader (installed with the GPU driver; only ggml-vulkan.dll needs it)",
    "nvcuda.dll": "CUDA driver",
}
LINUX_SYSTEM = re.compile(
    r"^(libc\.so\.6|libm\.so\.6|libdl\.so\.2|libpthread\.so\.0|librt\.so\.1|ld-linux.*|"
    r"libgcc_s\.so\.1|libstdc\+\+\.so\.6|libgomp\.so\.1)$"
)
LINUX_OPTIONAL = {
    "libvulkan.so.1": "Vulkan loader (only libggml-vulkan.so, a plugin, needs it)",
    # OpenSSL 3 is installed by default on every distro that meets the
    # glibc floor (Ubuntu 22.04+, Debian 12, RHEL 9, Fedora). Minimal
    # containers may lack it; the daemon's engine preflight then says so.
    "libssl.so.3": "OpenSSL 3 (default on Ubuntu 22.04+/Debian 12/RHEL 9)",
    "libcrypto.so.3": "OpenSSL 3 (default on Ubuntu 22.04+/Debian 12/RHEL 9)",
}
LINUX_MAX_GLIBC = (2, 35)  # Ubuntu 22.04 / Jetson JetPack 6
LINUX_MAX_GLIBCXX = (3, 4, 30)  # GCC 12 libstdc++ on Ubuntu 22.04
MAC_MIN_OS = (13, 3)


def ver(s):
    return tuple(int(x) for x in s.split("."))


def read(path):
    with open(path, "rb") as f:
        return f.read()


def windows_dlls(data):
    """The DLLs a Windows program or library needs: those it loads at once and
    those it loads when it first uses them (delay imports)."""

    def number(at, kind="I"):
        return struct.unpack_from("<" + kind, data, at)[0]

    head = number(0x3C)
    if data[:2] != b"MZ" or data[head : head + 4] != b"PE\0\0":
        raise ValueError("not a Windows program")
    options = head + 24
    tables = options + {0x10B: 96, 0x20B: 112}[number(options, "H")]  # 32, 64 bit
    # Where each section is in memory, and where in the file.
    first = options + number(head + 20, "H")
    sections = [
        struct.unpack_from("<4I", data, first + 40 * i + 8)
        for i in range(number(head + 6, "H"))
    ]

    def in_file(address):
        for size, start, size_in_file, at in sections:
            if start <= address < start + max(size, size_in_file):
                return at + address - start
        raise ValueError(f"nothing at {address:#x}")

    dlls = []
    # The number of a table, the length of its lines, and where on a line the
    # address of the name is. A line without a name ends the table.
    for table, length, name in ((1, 20, 12), (13, 32, 4)):
        address = number(tables + 8 * table) if table < number(tables - 4) else 0
        line = in_file(address) if address else None
        while line is not None and number(line + name):
            at = in_file(number(line + name))
            dlls.append(data[at : data.index(b"\0", at)].decode("ascii").lower())
            line += length
    return dlls


def check_windows(d, files):
    bundled = {os.path.basename(f).lower() for f in files}
    errs, notes = [], []
    for f in files:
        if not f.lower().endswith((".exe", ".dll")):
            continue
        try:
            dlls = windows_dlls(read(f))
        except (ValueError, KeyError, struct.error) as e:
            errs.append(f"{os.path.basename(f)} can't be read: {e}")
            continue
        for dll in dlls:
            if dll in bundled or WIN_SYSTEM.match(dll):
                continue
            if dll in WIN_OPTIONAL:
                notes.append(f"{os.path.basename(f)} -> {dll}: {WIN_OPTIONAL[dll]}")
                continue
            errs.append(
                f"{os.path.basename(f)} needs {dll}, which is not bundled and not part of Windows"
            )
    return errs, notes


def mac_needs(data):
    """The libraries a macOS program or library needs, without those that may
    be missing (weak links), and the oldest macOS it runs on. A file may hold
    several programs, one for each processor. [] when it holds none."""
    if data[:4] == b"\xca\xfe\xba\xbe":
        found = []
        for i in range(struct.unpack_from(">I", data, 4)[0]):
            at, size = struct.unpack_from(">2I", data, 8 + 20 * i + 8)
            found += mac_needs(data[at : at + size])
        return found
    if data[:4] != b"\xcf\xfa\xed\xfe":  # 64 bit, as every current Mac is
        return []
    libraries, oldest, at = [], None, 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size, value = struct.unpack_from("<3I", data, at)
        if command == 0xC:  # LC_LOAD_DYLIB
            libraries.append(data[at + value : at + size].rstrip(b"\0").decode())
        elif command == 0x32:  # LC_BUILD_VERSION
            version = struct.unpack_from("<I", data, at + 12)[0]
            oldest = (version >> 16, version >> 8 & 0xFF)
        at += size
    return [(libraries, oldest)]


def check_mac(d, files):
    bundled = {os.path.basename(f) for f in files}
    errs, notes = [], []
    for f in files:
        if os.path.islink(f):
            continue
        try:
            programs = mac_needs(read(f))
        except (ValueError, struct.error) as e:
            errs.append(f"{os.path.basename(f)} can't be read: {e}")
            continue
        for libraries, oldest in programs:
            for n in libraries:
                if n.startswith(("/usr/lib/", "/System/")):
                    continue
                if (
                    n.startswith(("@rpath/", "@loader_path/"))
                    and os.path.basename(n) in bundled
                ):
                    continue
                errs.append(f"{os.path.basename(f)} needs {n}")
            if oldest and oldest > MAC_MIN_OS:
                errs.append(
                    f"{os.path.basename(f)} needs macOS {oldest[0]}.{oldest[1]} > {MAC_MIN_OS}"
                )
    notes.append(f"minimum macOS {MAC_MIN_OS[0]}.{MAC_MIN_OS[1]}")
    return errs, notes


def check_linux(d, files):
    bundled = {os.path.basename(f) for f in files}
    errs, notes = [], []
    for f in files:
        if os.path.islink(f) or not os.path.isfile(f):
            continue
        try:
            dyn = subprocess.run(
                ["readelf", "-d", f], capture_output=True, text=True
            ).stdout
        except FileNotFoundError:
            sys.exit("readelf not found (install binutils)")
        if "Dynamic section" not in dyn:
            continue
        for lib in re.findall(r"Shared library: \[(.*?)\]", dyn):
            if lib in bundled or LINUX_SYSTEM.match(lib):
                continue
            if lib in LINUX_OPTIONAL:
                notes.append(f"{os.path.basename(f)} -> {lib}: {LINUX_OPTIONAL[lib]}")
                continue
            errs.append(
                f"{os.path.basename(f)} needs {lib}, which is not bundled and not guaranteed on the OS"
            )
        syms = subprocess.run(
            ["readelf", "-V", f], capture_output=True, text=True
        ).stdout
        g = [ver(x) for x in re.findall(r"GLIBC_([0-9.]+)", syms)]
        if g and max(g) > LINUX_MAX_GLIBC:
            errs.append(
                f"{os.path.basename(f)} needs glibc {'.'.join(map(str, max(g)))} > {'.'.join(map(str, LINUX_MAX_GLIBC))}"
            )
        c = [ver(x) for x in re.findall(r"GLIBCXX_([0-9.]+)", syms)]
        if c and max(c) > LINUX_MAX_GLIBCXX:
            errs.append(
                f"{os.path.basename(f)} needs libstdc++ GLIBCXX_{'.'.join(map(str, max(c)))} > {'.'.join(map(str, LINUX_MAX_GLIBCXX))}"
            )
    notes.append(f"glibc <= {'.'.join(map(str, LINUX_MAX_GLIBC))} (Ubuntu 22.04)")
    return errs, notes


def main():
    bad = False
    for d in sys.argv[1:]:
        name = os.path.basename(os.path.normpath(d))
        files = sorted(glob.glob(os.path.join(d, "*")))
        fn = (
            check_windows
            if name.startswith("win")
            else check_mac if name.startswith("mac") else check_linux
        )
        errs, notes = fn(d, files)
        print(f"== {name}: {'FAIL' if errs else 'OK'}")
        for n in sorted(set(notes)):
            print(f"   note: {n}")
        for e in sorted(set(errs)):
            print(f"   ERROR: {e}")
        bad |= bool(errs)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
