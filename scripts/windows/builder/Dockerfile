# =============================================================================
# FILE: scripts/windows/builder/Dockerfile
# PURPOSE:
#   The two files that a NODE on Windows needs for WireGuard:
#
#     tunnel.dll      runs a tunnel as a Windows service. Compiled here from
#                     the released source that go.mod names; Go refuses a
#                     source that doesn't match go.sum.
#     wireguard.dll   the driver. It must be signed by its makers for Windows
#                     to load it, so it comes from their archive, whose
#                     SHA-256 is below.
#
#   scripts/windows/fetch-wireguard-dlls.sh runs it. To update WireGuard:
#     cd scripts/windows/builder && go get -tool \
#       golang.zx2c4.com/wireguard/windows/embeddable-dll-service@<version>
#   and for the driver, the address and the SHA-256 below.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
FROM golang:1.26.12-bookworm@sha256:d82c8c8dab5c865232fec0667bc1d1e7796800739ec1cac0c9ba88dd744adeb0 AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc-mingw-w64-x86-64-win32 unzip \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
RUN CC=x86_64-w64-mingw32-gcc-win32 GOOS=windows GOARCH=amd64 CGO_ENABLED=1 \
    go build -mod=readonly -trimpath -buildvcs=false -buildmode=c-shared -ldflags='-s -w -buildid=' \
    -o /out/tunnel.dll golang.zx2c4.com/wireguard/windows/embeddable-dll-service
ADD --checksum=sha256:dceb30a9bc4be48cce0f74160fc88a585a2c2627366e8f846fc6658f9038dace \
    https://download.wireguard.com/wireguard-nt/wireguard-nt-1.1.zip /tmp/driver.zip
RUN unzip -q -j /tmp/driver.zip wireguard-nt/bin/amd64/wireguard.dll -d /out

# Only the two files: "docker build --output" writes them into a folder.
FROM scratch
COPY --from=build /out/tunnel.dll /out/wireguard.dll /
