#!/bin/bash
# =============================================================================
# FILE: scripts/ask-password.sh
# =============================================================================
# PURPOSE:
#   Asks for the password of this computer in a window of the desktop, for
#   sudo (its SUDO_ASKPASS). The installer uses it when the Launcher started
#   it, because nobody can type into its output there. The window belongs to
#   the desktop, and the password goes to sudo only: the Launcher never sees
#   it, and it is written nowhere.
#
#       scripts/ask-password.sh --check   exit code 0 when there is such a window
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
[[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]] || exit 1
text="NETTRADES installs programs on this computer. Your password for this computer:"
for program in zenity kdialog ssh-askpass; do
    command -v "$program" > /dev/null || continue
    [[ "${1:-}" != --check ]] || exit 0
    case "$program" in
        zenity) exec zenity --password --title="$text" ;;
        kdialog) exec kdialog --title "NETTRADES" --password "$text" ;;
        *) exec ssh-askpass "$text" ;;
    esac
done
exit 1
