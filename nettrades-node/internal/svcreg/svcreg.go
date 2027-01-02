// =============================================================================
// FILE: nettrades-node/internal/svcreg/svcreg.go
// PURPOSE:
//   Renders the OS service definitions for the Node daemon (issue #70):
//     Linux   systemd user unit   nettrades-node.service
//     macOS   launchd LaunchAgent ai.nettrades.node.plist
//   (Windows uses the Service Control Manager directly; see
//   service_windows.go.)
//
//   Both are USER-level units: the daemon runs as the logged-in user so that
//   the API token lives in that user's keychain / Secret Service and the
//   Launcher, running as the same user, can read it. A system-wide unit would
//   run as another account whose keychain the user cannot read.
//
//   HARDENING (systemd): only directives that work in a user unit without
//   user namespaces are used. The namespace-based ones (ProtectSystem,
//   ProtectHome, PrivateTmp, ProtectKernel*, ProtectControlGroups,
//   PrivateDevices) imply PrivateUsers=yes in a user unit: supplementary
//   groups are unmapped, so a user in the render/video group loses access to
//   /dev/kfd and /dev/dri and ROCm/Vulkan inference breaks; and Ubuntu 24.04
//   (the reference OS) restricts unprivileged user namespaces, so the unit
//   could fail to start at all. MemoryDenyWriteExecute is not set because GPU
//   drivers JIT-compile kernels.
//
//   USER UNITS AND LOGOUT: a systemd user unit stops when the user's last
//   session ends unless lingering is enabled (`loginctl enable-linger`).
//   install prints that hint; an always-on headless Node should enable it.
//
//   LAUNCHD: ProcessType=Interactive tells macOS not to apply App Nap / CPU
//   throttling, which would slow token generation; the agent only runs while
//   the user is logged in. AssociatedBundleIdentifiers tells macOS that the
//   agent belongs to the Launcher. macOS asks the person before a LaunchAgent
//   may connect to other computers in the same network, as a NODE that joined
//   a Coordinator does. With it the question has the Launcher's name and words
//   (launcher/package.json), and one answer counts for both.
//
//   The renderers are pure functions so they are unit-tested on any OS. Every
//   argument is validated: a path or flag containing a newline, a NUL or a
//   control character is refused, because it could inject extra directives
//   into the unit file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package svcreg

import (
	"errors"
	"fmt"
	"html"
	"strconv"
	"strings"
	"unicode"
)

const (
	SystemdUnitName = "nettrades-node.service"
	LaunchdLabel    = "ai.nettrades.node"
	LaunchdFile     = "ai.nettrades.node.plist"
	// LauncherBundle is the appId in launcher/package.json.
	LauncherBundle = "ai.nettrades.launcher"
	// TunnelLabel is the LaunchDaemon of the tunnel (wireguard_darwin.go).
	TunnelLabel = "ai.nettrades.wireguard"
)

func validate(exe string, args []string) error {
	if exe == "" || !strings.HasPrefix(exe, "/") {
		return errors.New("svcreg: executable must be an absolute path")
	}
	for _, s := range append([]string{exe}, args...) {
		for _, r := range s {
			if unicode.IsControl(r) {
				return fmt.Errorf("svcreg: control character in %q", s)
			}
		}
	}
	return nil
}

// systemdQuote quotes one word for an ExecStart= line. systemd splits on
// whitespace and honours double quotes, backslash escapes, and %-specifiers.
func systemdQuote(s string) string {
	s = strings.ReplaceAll(s, `\`, `\\`)
	s = strings.ReplaceAll(s, `"`, `\"`)
	s = strings.ReplaceAll(s, `%`, `%%`)
	s = strings.ReplaceAll(s, `$`, `$$`)
	return `"` + s + `"`
}

// SystemdUnit renders a user unit that runs `exe args...`.
//
// memoryMax caps the system memory of the daemon and its llama-server
// together (MemoryMax=, in bytes; 0 leaves it out), and OOMScoreAdjust=500
// makes the kernel stop the Node before the desktop session when memory
// runs out (host safety, issue #171). Raising the OOM score needs no
// privilege, so both work in a user unit. MemoryMax= needs the memory
// controller delegated to the user manager, which current systemd does by
// default; without it systemd ignores the line.
func SystemdUnit(exe string, args []string, memoryMax uint64) (string, error) {
	if err := validate(exe, args); err != nil {
		return "", err
	}
	limits := "OOMScoreAdjust=500\n"
	if memoryMax > 0 {
		limits += "MemoryMax=" + strconv.FormatUint(memoryMax, 10) + "\n"
	}
	words := []string{systemdQuote(exe)}
	for _, a := range args {
		words = append(words, systemdQuote(a))
	}
	return `[Unit]
Description=NETTRADES Node (llama-server supervisor and local API)
After=network-online.target

[Service]
Type=simple
ExecStart=` + strings.Join(words, " ") + `
Restart=on-failure
RestartSec=5
# The daemon stops llama-server itself (SIGTERM, then kill after 10s).
# mixed: SIGTERM to the daemon only, SIGKILL to anything left after the timeout.
# 90 s: a GPU worker first drains, up to 40 s (--drain-seconds, drain.go).
KillMode=mixed
TimeoutStopSec=90
UMask=0077

# Host safety: the Node is stopped before the desktop when memory runs out,
# and cannot use the memory the operating system and desktop need.
` + limits + `
# Hardening that works in a user unit without user namespaces.
NoNewPrivileges=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
SystemCallArchitectures=native
# Deliberately NOT set (see internal/svcreg header):
#   ProtectSystem/ProtectHome/PrivateTmp/ProtectKernelTunables/
#   ProtectControlGroups/PrivateDevices - in a user unit they imply
#   PrivateUsers=yes, which unmaps the render/video groups needed for
#   /dev/kfd and /dev/dri (AMD/Intel GPUs), and Ubuntu 24.04 restricts the
#   unprivileged user namespaces they need.
#   MemoryDenyWriteExecute - GPU drivers JIT-compile kernels.

[Install]
WantedBy=default.target
`, nil
}

// LaunchdPlist renders a LaunchAgent that runs `exe args...` at login and
// keeps it alive. logPath receives stdout and stderr.
func LaunchdPlist(exe string, args []string, logPath string) (string, error) {
	return launchd(LaunchdLabel, `	<key>ProcessType</key>
	<string>Interactive</string>
	<key>ExitTimeOut</key>
	<integer>90</integer>
`, exe, args, logPath)
}

// TunnelPlist renders the LaunchDaemon of the encrypted connection to the
// Coordinator. It starts with the computer, before anybody signs in.
func TunnelPlist(exe string, args []string, logPath string) (string, error) {
	return launchd(TunnelLabel, "", exe, args, logPath)
}

func launchd(label, more, exe string, args []string, logPath string) (string, error) {
	if err := validate(exe, args); err != nil {
		return "", err
	}
	if err := validate(logPath, nil); err != nil {
		return "", err
	}
	var b strings.Builder
	b.WriteString(`<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>` + label + `</string>
	<key>AssociatedBundleIdentifiers</key>
	<string>` + LauncherBundle + `</string>
	<key>ProgramArguments</key>
	<array>
`)
	for _, w := range append([]string{exe}, args...) {
		b.WriteString("\t\t<string>" + html.EscapeString(w) + "</string>\n")
	}
	b.WriteString(`	</array>
	<key>RunAtLoad</key>
	<true/>
	<key>KeepAlive</key>
	<true/>
` + more + `	<key>StandardOutPath</key>
	<string>` + html.EscapeString(logPath) + `</string>
	<key>StandardErrorPath</key>
	<string>` + html.EscapeString(logPath) + `</string>
</dict>
</plist>
`)
	return b.String(), nil
}
