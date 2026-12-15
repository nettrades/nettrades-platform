// =============================================================================
// FILE: nettrades-netsvc/internal/svcreg/svcreg.go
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
	"strings"
	"unicode"
)

const (
	SystemdUnitName = "nettrades-node.service"
	LaunchdLabel    = "ai.nettrades.node"
	LaunchdFile     = "ai.nettrades.node.plist"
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
func SystemdUnit(exe string, args []string) (string, error) {
	if err := validate(exe, args); err != nil {
		return "", err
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
# Give llama-server time to stop cleanly before systemd sends SIGKILL.
TimeoutStopSec=30

[Install]
WantedBy=default.target
`, nil
}

// LaunchdPlist renders a LaunchAgent that runs `exe args...` at login and
// keeps it alive. logPath receives stdout and stderr.
func LaunchdPlist(exe string, args []string, logPath string) (string, error) {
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
	<string>` + LaunchdLabel + `</string>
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
	<key>ProcessType</key>
	<string>Interactive</string>
	<key>StandardOutPath</key>
	<string>` + html.EscapeString(logPath) + `</string>
	<key>StandardErrorPath</key>
	<string>` + html.EscapeString(logPath) + `</string>
</dict>
</plist>
`)
	return b.String(), nil
}
