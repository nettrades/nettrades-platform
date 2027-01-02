// =============================================================================
// FILE: nettrades-node/internal/sandbox/seatbelt.go
// PURPOSE:
//   A policy as macOS's sandbox reads it (#246): a text of rules, where
//   everything is refused that isn't named. seatbelt_darwin.go uses it. It is
//   built on every system, so that it can be tested on every one.
//
//   The graphics card is the difficult part. Metal speaks to drivers and to
//   services of macOS, and when one is refused it only says that there is no
//   graphics card: the engine then works, and is slow. The names below are those
//   that Chromium allows its own graphics process, which runs in the same sandbox
//   on every kind of Mac (sandbox/policy/mac/gpu.sb), without what that needs for
//   video, sound and windows.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package sandbox

import (
	"fmt"
	"path/filepath"
	"strings"
	"unicode"
)

// Every program gets these, or it can't start.
const seatbeltStart = `(version 1)
(deny default)
(allow signal (target self))
(allow process-info* (target self))
(allow sysctl-read)
; Names, sizes and times of files, not what is in them: a path is looked up step
; by step from the top.
(allow file-read-metadata)
(allow file-read-data (literal "/"))
(allow file-read* file-map-executable
  (subpath "/usr/lib")
  (subpath "/System/Library")
  (subpath "/System/Cryptexes")
  (subpath "/System/Volumes/Preboot/Cryptexes")
  (subpath "/Library/Apple/System/Library"))
(allow file-read*
  (subpath "/usr/share")
  (subpath "/private/var/db/timezone")
  (subpath "/private/var/db/dyld"))
(allow file-read* file-write-data
  (literal "/dev/null")
  (literal "/dev/zero"))
(allow file-read* (literal "/dev/random") (literal "/dev/urandom"))
(allow file-read* file-write-data file-ioctl (literal "/dev/dtracehelper"))
(allow mach-lookup
  (global-name "com.apple.system.logger")
  (global-name "com.apple.logd")
  (global-name "com.apple.system.opendirectoryd.libinfo"))
`

const seatbeltGraphics = `(allow iokit-open
  (iokit-connection "IOAccelerator")
  (iokit-user-client-class "AGPMClient")
  (iokit-user-client-class "AppleGraphicsControlClient")
  (iokit-user-client-class "AppleGraphicsPolicyClient")
  (iokit-user-client-class "AppleMGPUPowerControlClient")
  (iokit-user-client-class "IOAccelerationUserClient")
  (iokit-user-client-class "IOSurfaceRootUserClient")
  (iokit-user-client-class "IOSurfaceSendRight")
  (iokit-user-client-class "RootDomainUserClient"))
(allow iokit-get-properties)
(allow ipc-posix-shm)
(allow user-preference-read)
(allow mach-lookup
  (global-name "com.apple.bsd.dirhelper")
  (global-name "com.apple.CARenderServer")
  (global-name "com.apple.CoreServices.coreservicesd")
  (global-name "com.apple.cvmsServ")
  (global-name "com.apple.gpumemd.source")
  (global-name "com.apple.PowerManagement.control")
  (global-name "com.apple.system.notification_center")
  (global-name "com.apple.system.opendirectoryd.membership")
  (xpc-service-name "com.apple.MTLCompilerService"))
(allow file-read* (subpath "/Library/GPUBundles"))
`

// seatbelt writes the rules for p. cache is the folder where Metal keeps the
// programs that it has compiled for the graphics card, or "".
func seatbelt(p Policy, cache string) (string, error) {
	var b strings.Builder
	b.WriteString(seatbeltStart)
	rule := func(what, filter, path string) error {
		q, err := seatbeltQuote(path)
		if err == nil {
			fmt.Fprintf(&b, "(allow %s (%s %s))\n", what, filter, q)
		}
		return err
	}
	var err error
	add := func(what, filter string, paths ...string) {
		for _, path := range paths {
			if err == nil {
				err = rule(what, filter, path)
			}
		}
	}
	// A folder with a program has its libraries too.
	add("file-read* file-map-executable", "subpath", p.Read...)
	add("file-read* file-write*", "subpath", p.Write...)
	add("process-exec file-read* file-map-executable", "literal", p.Exec...)
	if p.Graphics {
		b.WriteString(seatbeltGraphics)
		if cache != "" {
			// Without it the graphics card works, and every start takes longer.
			for _, of := range []string{"com.apple.metal", "com.apple.metalfe", "com.apple.gpuarchiver"} {
				for _, in := range []string{cache, filepath.Join(cache, "llama-server")} {
					add("file-read* file-write*", "subpath", filepath.Join(in, of))
				}
			}
			add("file-read* file-write-create", "literal", cache, filepath.Join(cache, "llama-server"))
		}
	}
	if p.BindPort > 0 {
		// "localhost" is this computer only, by IPv4 and IPv6. There is no rule
		// for connections that it makes itself, so there are none.
		fmt.Fprintf(&b, "(allow network-bind network-inbound (local tcp \"localhost:%d\"))\n", p.BindPort)
	}
	return b.String(), err
}

// seatbeltQuote is a path as a text in the rules. One that could end the text
// and begin a rule of its own is refused.
func seatbeltQuote(path string) (string, error) {
	if !filepath.IsAbs(path) {
		return "", fmt.Errorf("sandbox: %q isn't an absolute path", path)
	}
	for _, r := range path {
		if unicode.IsControl(r) {
			return "", fmt.Errorf("sandbox: control character in %q", path)
		}
	}
	return `"` + strings.NewReplacer(`\`, `\\`, `"`, `\"`).Replace(path) + `"`, nil
}
