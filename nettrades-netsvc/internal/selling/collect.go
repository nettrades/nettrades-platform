// =============================================================================
// FILE: nettrades-netsvc/internal/selling/collect.go
// PURPOSE:
//   Gathers the Facts that Decide (selling.go) needs, on the computer itself:
//   where gVisor's runsc is and whether it can be trusted, the NVIDIA driver
//   versions it accepts, and whether the TPM supports measured boot. The
//   GPUs come from the gpu package, and the "dedicated" marking from the
//   caller.
//
//   runsc is looked for only in fixed system directories, never through
//   PATH, so a runsc placed earlier in someone's PATH can't stand in for the
//   real one. It is trusted only when only root can change it: a regular
//   file (not a symbolic link), executable, owned by root and not writable
//   by the group or by others, in a directory that is owned by root and not
//   writable by the group or by others. An untrusted runsc is never run.
//
//   Everything Collect reads goes through Env, so tests replace the
//   directories, the system root, the file-owner lookup and the command
//   runner, and need no GPU, runsc or TPM.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package selling

import (
	"context"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

// RunscDirs are the only directories runsc is looked for in, in order:
// /usr/local/bin, where gVisor's install guide puts it, then /usr/bin, where
// packages put it.
var RunscDirs = []string{"/usr/local/bin", "/usr/bin"}

// runscTimeout caps `runsc nvproxy list-supported-drivers`. The list is
// compiled into runsc, so it answers at once.
const runscTimeout = 10 * time.Second

// Env is everything Collect reads from. DefaultEnv is the real computer.
type Env struct {
	OS        string   // runtime.GOOS
	RunscDirs []string // where runsc is looked for
	// SysRoot is "/" on a real computer. sysfs and securityfs are read
	// below it.
	SysRoot string
	// Run runs runsc, with the arguments as an array, never through a shell.
	Run gpu.Runner
	// Owner returns the user ID of a file's owner, and false when it can't
	// be read.
	Owner func(os.FileInfo) (uint32, bool)
}

// DefaultEnv is the Env of this computer.
func DefaultEnv() Env {
	return Env{
		OS:        runtime.GOOS,
		RunscDirs: RunscDirs,
		SysRoot:   "/",
		Run:       gpu.ExecRunner{Timeout: runscTimeout},
		Owner:     fileOwner,
	}
}

// Collect gathers the facts of this computer. gpus is a gpu.Detect result.
// dedicated is the administrator's marking: pass false until the
// Coordinator can send it. On a computer that isn't Linux nothing else is
// read, because Decide's answer is already "no".
func Collect(ctx context.Context, env Env, gpus gpu.Result, dedicated bool) Facts {
	f := Facts{OS: env.OS, GPUs: gpus, Dedicated: dedicated}
	if env.OS != "linux" {
		return f
	}
	f.Runsc = findRunsc(env)
	if f.Runsc.Path != "" && f.Runsc.Untrusted == "" && hasNVIDIA(gpus) {
		f.Runsc.SupportedDrivers, f.Runsc.DriversErr = runscDrivers(ctx, env, f.Runsc.Path)
	}
	f.TPM = readTPM(env.SysRoot)
	return f
}

// Check collects this computer's facts and decides, for the daemon's
// GET /v1/selling/eligibility (issue #214). The computer is always reported
// as not dedicated, because the administrator's marking comes from the
// Coordinator, which can't send it yet; so the answer is "no" for now, with
// every other reason that applies.
func Check(ctx context.Context, env Env, gpus gpu.Result) Decision {
	return Decide(Collect(ctx, env, gpus, false), TestedList)
}

func hasNVIDIA(r gpu.Result) bool {
	for _, g := range r.GPUs {
		if g.Vendor == "nvidia" {
			return true
		}
	}
	return false
}

// findRunsc returns the first runsc in env.RunscDirs, with the reason it
// can't be trusted, if it can't.
func findRunsc(env Env) Runsc {
	for _, dir := range env.RunscDirs {
		p := filepath.Join(dir, "runsc")
		fi, err := os.Lstat(p)
		if err != nil {
			continue
		}
		return Runsc{Path: p, Untrusted: untrusted(env, fi, dir)}
	}
	return Runsc{}
}

// untrusted says why the runsc file fi, in directory dir, can't be trusted,
// or "" when only root can change it.
func untrusted(env Env, fi os.FileInfo, dir string) string {
	switch {
	case !fi.Mode().IsRegular():
		return "it isn't a regular file"
	case fi.Mode().Perm()&0o111 == 0:
		return "it isn't executable"
	case fi.Mode().Perm()&0o022 != 0:
		return "it is writable by the group or by others"
	}
	uid, ok := env.Owner(fi)
	switch {
	case !ok:
		return "its owner can't be read"
	case uid != 0:
		return "it isn't owned by root"
	}
	di, err := os.Lstat(dir)
	switch {
	case err != nil:
		return "its directory can't be read"
	case !di.IsDir():
		return "its directory isn't a real directory"
	case di.Mode().Perm()&0o022 != 0:
		return "its directory is writable by the group or by others"
	}
	if uid, ok := env.Owner(di); !ok || uid != 0 {
		return "its directory isn't owned by root"
	}
	return ""
}

// runscDrivers runs `runsc nvproxy list-supported-drivers`. It prints one
// driver version per line: the versions this runsc accepts when it starts a
// sandbox with a GPU. It returns the versions, or why they can't be read.
func runscDrivers(ctx context.Context, env Env, path string) ([]string, string) {
	ctx, cancel := context.WithTimeout(ctx, runscTimeout)
	defer cancel()
	out, err := env.Run.Run(ctx, path, "nvproxy", "list-supported-drivers")
	if err != nil {
		return nil, "runsc nvproxy list-supported-drivers failed: " + err.Error()
	}
	vs := parseSupportedDrivers(out)
	if len(vs) == 0 {
		return nil, "runsc listed no NVIDIA driver versions"
	}
	return vs, ""
}

// parseSupportedDrivers keeps the lines that are driver versions and
// ignores anything else, so a line in any other form never counts as a
// supported version.
func parseSupportedDrivers(out []byte) []string {
	var vs []string
	for _, line := range strings.Split(string(out), "\n") {
		line = strings.TrimSpace(line)
		if _, ok := parseVersion(line); ok {
			vs = append(vs, line)
		}
	}
	return vs
}

// readTPM reports whether a TPM 2.0 and the firmware's boot measurement log
// are present. tpm_version_major is in sysfs. The log is in securityfs,
// which is usually readable only by root: a daemon that can't see it gets
// "no log", so the computer isn't sold.
func readTPM(root string) TPM {
	b, err := os.ReadFile(filepath.Join(root, "sys", "class", "tpm", "tpm0", "tpm_version_major"))
	if err != nil || strings.TrimSpace(string(b)) != "2" {
		return TPM{}
	}
	_, err = os.Stat(filepath.Join(root, "sys", "kernel", "security", "tpm0", "binary_bios_measurements"))
	return TPM{Version2: true, MeasuredBootLog: err == nil}
}
