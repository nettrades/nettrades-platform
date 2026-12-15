#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/build-llama-arm64.sh
# PURPOSE:
#   Builds llama-server for linux/arm64 from the pinned llama.cpp source so
#   it runs on Ubuntu 22.04 / NVIDIA Jetson (JetPack 6) and newer.
#
#   Why not the upstream binary: the upstream linux-arm64 release is built
#   on Ubuntu 24.04 and needs glibc 2.38 and libstdc++ GLIBCXX_3.4.32, so it
#   does not even load on Ubuntu 22.04 (verified against Ubuntu 22.04's own
#   libraries in the issue #70 testing).
#
#   How: GCC 12 cross-compiles against an Ubuntu 22.04 arm64 sysroot built
#   from pinned, SHA-256-checked .deb files (launcher/node-runtime.lock.json).
#   The result needs at most glibc 2.35 and GLIBCXX_3.4.30, links the C++
#   runtime as a shared library (one copy for all llama.cpp libraries), has
#   no OpenSSL or OpenMP dependency, no embedded web UI (LLAMA_USE_PREBUILT_UI=OFF:
#   the build would otherwise download it from huggingface.co and fall back to
#   "latest", which is not reproducible; the daemon runs --no-ui anyway),
#   and keeps upstream's dynamic CPU-variant
#   backends armv8.0 ... armv8.6 (armv9.2+SME needs GCC 13; see the patch).
#
#   (A first attempt used `zig c++`. zig links libc++ statically into EVERY
#   shared library, so C++ objects crossing libllama -> libllama-server-impl
#   were freed by a different allocator copy: "free(): invalid pointer".)
#
#   CPU only: a CUDA build for Jetson GPUs needs the CUDA toolkit and is a
#   separate follow-up.
#
# USAGE: scripts/build-llama-arm64.sh <out-dir>
#   Needs: git, cmake (>= 3.24), ninja, python3, dpkg-deb, curl,
#   g++-12-aarch64-linux-gnu and binutils-aarch64-linux-gnu
#   (apt install g++-12-aarch64-linux-gnu binutils-aarch64-linux-gnu).
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
set -euo pipefail

OUT="${1:?usage: $0 <out-dir>}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCK="$ROOT/launcher/node-runtime.lock.json"
die() { echo "ERROR: $*" >&2; exit 1; }
b() { node -e 'const b=require(process.argv[1]).llama_cpp.assets["linux-arm64"].build;
  const v=process.argv[2].split(".").reduce((o,k)=>o[k],b); process.stdout.write(typeof v==="string"?v:JSON.stringify(v))' "$LOCK" "$1"; }
TAG="$(b tag)"; COMMIT="$(b commit)"; CXX="$(b compiler)"; BASE="$(b sysroot.base)"
[[ "$TAG" =~ ^b[0-9]+$ && "$COMMIT" =~ ^[0-9a-f]{40}$ ]] || die "bad tag/commit in lock"
[[ "$CXX" =~ ^aarch64-linux-gnu-g\+\+-[0-9]+$ ]] || die "bad compiler in lock"
[[ "$BASE" =~ ^https?://ports\.ubuntu\.com/ubuntu-ports/$ ]] || die "unexpected sysroot base"
CC="${CXX/g++/gcc}"
command -v "$CXX" >/dev/null || die "$CXX not installed (apt install g++-12-aarch64-linux-gnu)"
STRIP="$(command -v aarch64-linux-gnu-strip || command -v llvm-strip || true)"
[[ -n "$STRIP" ]] || die "need aarch64-linux-gnu-strip (binutils-aarch64-linux-gnu) or llvm-strip"

WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
SYSROOT="$WORK/sysroot"; mkdir -p "$SYSROOT" "$WORK/debs"

# 1. Sysroot from pinned packages.
node -e 'for (const d of require(process.argv[1]).llama_cpp.assets["linux-arm64"].build.sysroot.debs) console.log(d.path + " " + d.sha256)' "$LOCK" |
while read -r path sha; do
    [[ "$path" =~ ^pool/[a-z]+/[a-z0-9+./_-]+\.deb$ && "$sha" =~ ^[0-9a-f]{64}$ ]] || die "bad deb entry $path"
    f="$WORK/debs/$(basename "$path")"
    curl -fsSL --retry 3 -o "$f" "$BASE$path"
    got="$(sha256sum "$f" | cut -d' ' -f1)"
    [[ "$got" == "$sha" ]] || die "$(basename "$path"): sha256 $got != pinned $sha"
    dpkg-deb -x "$f" "$SYSROOT"
done
# Absolute symlinks in the .debs point at the build host's /; make them
# relative to the sysroot (some extractors store them as plain files).
python3 -I - "$SYSROOT" <<'PY'
import os, sys
root = sys.argv[1]
for dp, _, fs in os.walk(root):
    for f in fs:
        p = os.path.join(dp, f)
        if os.path.islink(p):
            t = os.readlink(p)
        elif os.path.getsize(p) < 300:
            try: t = open(p, "rb").read().decode().strip()
            except Exception: continue
            if not (t.startswith("/") and "\n" not in t and " " not in t): continue
        else:
            continue
        if t.startswith("/") and os.path.exists(root + t):
            os.remove(p); os.symlink(os.path.relpath(root + t, dp), p)
PY

# 2. Pinned source.
git clone --quiet --depth 1 --branch "$TAG" https://github.com/ggml-org/llama.cpp "$WORK/src"
got="$(git -C "$WORK/src" rev-parse HEAD)"
[[ "$got" == "$COMMIT" ]] || die "tag $TAG is $got, lock says $COMMIT: refusing"

# Patch: llama.cpp guards its newest x64 CPU variants by compiler version
# but not armv9.2-a+sme, which needs GCC 13+. GCC 13 cannot target the
# Ubuntu 22.04 C++ runtime, so build those two variants only with a
# compiler that supports them. CPUs with SME use the armv8.6 (SVE2/i8mm)
# kernels instead; no Jetson or Raspberry Pi has SME. Fails loudly if the
# pinned source no longer matches.
python3 -I - "$WORK/src" <<'PY'
import sys
p = sys.argv[1] + "/ggml/src/CMakeLists.txt"
s = open(p).read()
old = """            ggml_add_cpu_backend_variant(armv9.2_1    DOTPROD FP16_VECTOR_ARITHMETIC SVE MATMUL_INT8 SME)
            ggml_add_cpu_backend_variant(armv9.2_2    DOTPROD FP16_VECTOR_ARITHMETIC SVE MATMUL_INT8 SVE2 SME)
"""
new = """            if (NOT CMAKE_C_COMPILER_ID STREQUAL "GNU" OR CMAKE_C_COMPILER_VERSION VERSION_GREATER_EQUAL 13)
                # armv9.2-a+sme needs GCC 13+ (NETTRADES patch, see scripts/build-llama-arm64.sh)
                ggml_add_cpu_backend_variant(armv9.2_1    DOTPROD FP16_VECTOR_ARITHMETIC SVE MATMUL_INT8 SME)
                ggml_add_cpu_backend_variant(armv9.2_2    DOTPROD FP16_VECTOR_ARITHMETIC SVE MATMUL_INT8 SVE2 SME)
            endif()
"""
if s.count(old) != 1:
    sys.exit("armv9.2 variant lines not found exactly once: the pinned source changed, update this patch")
open(p, "w").write(s.replace(old, new))
PY

# 3. Cross build.
# Debian's cross GCC also searches its own /usr/aarch64-linux-gnu/include
# (the BUILD host's glibc headers) BEFORE --sysroot. With Ubuntu 24.04
# headers, C++ calls strtol & co. as __isoc23_strtol (glibc 2.38), so the
# output would not load on Ubuntu 22.04. Use only the sysroot's headers and
# libraries: its glibc, its GCC 12 libstdc++, plus GCC's builtin headers.
GCCVER="$("$CXX" -dumpversion | cut -d. -f1)"
GCCINC="$("$CXX" -print-file-name=include)"
SYSINC="-nostdinc -isystem $GCCINC -isystem $SYSROOT/usr/include/aarch64-linux-gnu -isystem $SYSROOT/usr/include"
CXXINC="-nostdinc++ -isystem $SYSROOT/usr/include/c++/$GCCVER -isystem $SYSROOT/usr/include/aarch64-linux-gnu/c++/$GCCVER -isystem $SYSROOT/usr/include/c++/$GCCVER/backward"
LIBS="-L$SYSROOT/usr/lib/gcc/aarch64-linux-gnu/$GCCVER -L$SYSROOT/usr/lib/aarch64-linux-gnu -L$SYSROOT/lib/aarch64-linux-gnu"
[[ -d "$SYSROOT/usr/include/c++/$GCCVER" ]] || die "sysroot has no libstdc++ $GCCVER headers (compiler is GCC $GCCVER)"
cat > "$WORK/toolchain.cmake" <<CMAKE
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)
set(CMAKE_SYSROOT $SYSROOT)
set(CMAKE_C_COMPILER $CC)
set(CMAKE_CXX_COMPILER $CXX)
set(CMAKE_C_FLAGS_INIT "$SYSINC")
set(CMAKE_CXX_FLAGS_INIT "$CXXINC $SYSINC")
set(CMAKE_EXE_LINKER_FLAGS_INIT "$LIBS")
set(CMAKE_SHARED_LINKER_FLAGS_INIT "$LIBS")
set(CMAKE_MODULE_LINKER_FLAGS_INIT "$LIBS")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
CMAKE
cmake -S "$WORK/src" -B "$WORK/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_TOOLCHAIN_FILE="$WORK/toolchain.cmake" \
  -DBUILD_SHARED_LIBS=ON -DGGML_BACKEND_DL=ON -DGGML_CPU_ALL_VARIANTS=ON -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF \
  -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=ON \
  -DLLAMA_BUILD_NUMBER="${TAG#b}" \
  -DLLAMA_USE_PREBUILT_UI=OFF \
  -DCMAKE_BUILD_RPATH="\$ORIGIN" -DCMAKE_INSTALL_RPATH="\$ORIGIN" >/dev/null
mapfile -t targets < <(ninja -C "$WORK/build" -t targets all | grep -oE '^bin/libggml-cpu-[^:]+\.so' | sort -u)
(( ${#targets[@]} > 0 )) || die "no CPU variant targets found"
ninja -C "$WORK/build" bin/llama-server "${targets[@]}"

# 4. Collect and strip.
mkdir -p "$OUT"
(cd "$WORK/build/bin" && find . -maxdepth 1 \( -name llama-server -o -name '*.so*' \) -print0 | xargs -0 -I{} cp -P {} "$OUT/")
for f in "$OUT"/llama-server "$OUT"/*.so*; do
    [[ -L "$f" ]] || "$STRIP" --strip-unneeded "$f"
done
cp "$WORK/src/LICENSE" "$OUT/LICENSE"
echo "built llama-server $TAG ($COMMIT) for aarch64, Ubuntu 22.04 sysroot -> $OUT"
