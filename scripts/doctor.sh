#!/bin/bash
# =============================================================================
# FILE: scripts/doctor.sh
# =============================================================================
# PURPOSE: Every deployment check, with the fix for each one that fails.
#          `nettrades doctor` runs it.
#
#   Runs scripts/verify-deployment.sh with DOCTOR=1. The checks, their rules
#   and the exit code are verify-deployment.sh's own; DOCTOR=1 only adds a
#   "Fix:" line under each failure (the steps are in lib/doctor-hints.sh).
#
# USAGE:   ./scripts/doctor.sh [--verbose]
# EXITS:   verify-deployment.sh's exit code (0 healthy, 1 a check failed)
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOCTOR=1 exec bash "$SCRIPT_DIR/verify-deployment.sh" "$@"
