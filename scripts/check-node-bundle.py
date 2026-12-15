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
    Windows  PE import and delay-import tables (pefile)
    macOS    LC_LOAD_DYLIB (weak links allowed), minimum macOS (macholib)
    Linux    DT_NEEDED and the highest GLIBC_ symbol version (readelf/objdump)

USAGE: check-node-bundle.py <bundle-dir> [<bundle-dir> ...]
       pip install pefile macholib   (only needed for win/mac bundles)
"""

import glob
import os
import re
import subprocess
import sys

# Libraries guaranteed on every supported OS version.
WIN_SYSTEM = re.compile(
    r"^(kernel32|user32|advapi32|ws2_32|shell32|ole32|oleaut32|bcrypt|crypt32|ntdll|secur32|"
    r"winmm|shlwapi|gdi32|iphlpapi|dbghelp|powrprof|version|userenv|psapi|setupapi|cfgmgr32|"
    r"winhttp|wininet|rpcrt4|normaliz|dnsapi|mswsock|api-ms-win-.*|ucrtbase)\.dll$",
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


def check_windows(d, files):
    import pefile

    bundled = {os.path.basename(f).lower() for f in files}
    errs, notes = [], []
    for f in files:
        if not f.lower().endswith((".exe", ".dll")):
            continue
        pe = pefile.PE(f, fast_load=True)
        pe.parse_data_directories(
            directories=[
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
            ]
        )
        for attr in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
            for e in getattr(pe, attr, []):
                dll = e.dll.decode().lower()
                if dll in bundled or WIN_SYSTEM.match(dll):
                    continue
                if dll in WIN_OPTIONAL:
                    notes.append(f"{os.path.basename(f)} -> {dll}: {WIN_OPTIONAL[dll]}")
                    continue
                errs.append(
                    f"{os.path.basename(f)} needs {dll}, which is not bundled and not part of Windows"
                )
    return errs, notes


def check_mac(d, files):
    from macholib import mach_o
    from macholib.MachO import MachO

    bundled = {os.path.basename(f) for f in files}
    errs, notes = [], []
    for f in files:
        if os.path.islink(f):
            continue
        try:
            m = MachO(f)
        except Exception:
            continue
        for h in m.headers:
            for lc, cmd, data in h.commands:
                if lc.cmd == mach_o.LC_LOAD_DYLIB:
                    n = data.rstrip(b"\0").decode()
                    if n.startswith(("/usr/lib/", "/System/")):
                        continue
                    if (
                        n.startswith(("@rpath/", "@loader_path/"))
                        and os.path.basename(n) in bundled
                    ):
                        continue
                    errs.append(f"{os.path.basename(f)} needs {n}")
                elif lc.cmd == mach_o.LC_BUILD_VERSION:
                    v = cmd.minos
                    mv = (v >> 16, (v >> 8) & 0xFF)
                    if mv > MAC_MIN_OS:
                        errs.append(
                            f"{os.path.basename(f)} needs macOS {mv[0]}.{mv[1]} > {MAC_MIN_OS}"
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
