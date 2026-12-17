// =============================================================================
// FILE: nettrades-netsvc/internal/selling/selling.go
// PURPOSE:
//   Decides whether this computer can be sold on the NETTRADES marketplace
//   (issue #210, the first build step of #205; design:
//   docs/developer/marketplace-selling-capacity.md, section 6).
//
//   Security and data privacy come before selling. Buyers' work always runs
//   in a gVisor sandbox, with no weaker fallback. gVisor runs only on Linux,
//   and runs GPU work only on NVIDIA GPUs whose host driver version the
//   installed runsc release supports. So the answer is "yes" only when every
//   rule holds:
//
//     1. The computer runs Linux.
//     2. It has no GPU, or only NVIDIA GPUs whose family, and whose driver
//        version for that family, are on the NETTRADES tested list
//        (tested.go). The driver version must also be one the installed
//        runsc prints in `runsc nvproxy list-supported-drivers`: the list
//        runsc itself enforces when it starts a sandbox with a GPU.
//     3. runsc is installed in a fixed system directory and can be trusted
//        (collect.go).
//     4. The administrator has marked the computer as dedicated to
//        computing: no one uses it. Computers people use are never sold.
//     5. It has a TPM 2.0 and a boot measurement log, so measured boot can
//        verify it before it goes back to the organisation's own work.
//
//   Otherwise the answer is "no", with every failed rule, so the
//   administrator can see why. A check that couldn't be completed counts as
//   failed. Later selling code must get "yes" from Decide before it sells
//   anything, whatever the Coordinator asks.
//
//   Decide is a pure function of Facts, so every rule is tested without a
//   GPU, runsc or a TPM. Collect (collect.go) gathers the Facts on the
//   computer, and Check (collect.go) does both for the daemon's API.
//
//   The messages are shown to administrators, by the Launcher and later by
//   the Coordinator (issue #214). So they never carry file paths or raw
//   error text from commands, even when the Facts do: they name the rule
//   that failed, and what to run or check to see more.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package selling

import (
	"fmt"
	"sort"
	"strings"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

// Reason codes: stable identifiers for the Coordinator and the Launcher.
// Reason.Message is the sentence shown to the administrator.
const (
	ReasonNotLinux               = "not_linux"
	ReasonGPUDetectionFailed     = "gpu_detection_failed"
	ReasonGPUNotNVIDIA           = "gpu_not_nvidia"
	ReasonGPUNotTested           = "gpu_not_tested"
	ReasonDriverUnknown          = "driver_unknown"
	ReasonDriverNotTested        = "driver_not_tested"
	ReasonRunscMissing           = "runsc_missing"
	ReasonRunscUntrusted         = "runsc_untrusted"
	ReasonRunscDriversUnreadable = "runsc_drivers_unreadable"
	ReasonDriverNotInRunsc       = "driver_not_in_runsc"
	ReasonNotDedicated           = "not_dedicated"
	ReasonNoTPM2                 = "no_tpm2"
	ReasonNoMeasuredBoot         = "no_measured_boot"
	// ReasonCheckFailed: the check itself couldn't finish (it took too
	// long, or failed), so the computer counts as not sellable.
	ReasonCheckFailed = "check_failed"
)

// permanentReasons are technology limits: nothing the administrator can
// change on this computer makes them pass. gVisor runs only on Linux, and
// sandboxes GPU work only on NVIDIA GPUs.
var permanentReasons = map[string]bool{
	ReasonNotLinux:     true,
	ReasonGPUNotNVIDIA: true,
}

// Reason is one rule that failed. Permanent is true for a technology limit
// (permanentReasons); the other reasons can be fixed on the computer.
type Reason struct {
	Code      string `json:"code"`
	Message   string `json:"message"`
	Permanent bool   `json:"permanent"`
}

// Decision is the answer.
//
//   - CanSell is true only when no rule failed.
//   - Supported is false when a technology limit rules the computer out for
//     good (a permanent reason), and also when the check couldn't finish.
//     The Launcher then greys selling out. When Supported is true and
//     CanSell is false, the reasons say what to fix.
//
// The zero Decision is CanSell false and Supported false: by default a
// computer can't be sold, and selling stays greyed out.
type Decision struct {
	CanSell   bool     `json:"can_sell"`
	Supported bool     `json:"supported"`
	Reasons   []Reason `json:"reasons,omitempty"`
}

// CheckFailed is the answer when the check itself can't finish: the
// computer counts as not sellable and not supported, with one check_failed
// reason.
func CheckFailed(message string) Decision {
	return Decision{Reasons: []Reason{{Code: ReasonCheckFailed, Message: message}}}
}

// Runsc is what was found about gVisor's runsc on this computer.
type Runsc struct {
	// Path is where runsc was found, or "" when it isn't in any of the
	// fixed directories (RunscDirs).
	Path string
	// Untrusted says why the runsc at Path can't be trusted, or "" when it
	// can. An untrusted runsc is never run.
	Untrusted string
	// SupportedDrivers is what `runsc nvproxy list-supported-drivers`
	// printed. It is read only when the computer has an NVIDIA GPU.
	SupportedDrivers []string
	// DriversErr says why that list couldn't be read, or "" when it was.
	DriversErr string
}

// TPM is what was found about the computer's TPM.
type TPM struct {
	Version2        bool // a TPM 2.0 is present
	MeasuredBootLog bool // the firmware's boot measurement log is present
}

// Facts are everything Decide needs to know about the computer.
type Facts struct {
	OS    string     // runtime.GOOS
	GPUs  gpu.Result // from gpu.Detect, with any per-vendor errors
	Runsc Runsc
	TPM   TPM
	// Dedicated is the administrator's marking that no one uses this
	// computer. It comes from the Coordinator. Until the Coordinator can
	// send it, callers pass false, so nothing can be sold.
	Dedicated bool
}

// Decide applies the rules to the facts. It reports every failed rule once,
// in a fixed order. On a computer that isn't Linux it reports only that,
// because nothing else can change the answer.
func Decide(f Facts, tested []TestedGPU) Decision {
	var d decider
	if f.OS != "linux" {
		d.add(ReasonNotLinux, fmt.Sprintf("gVisor runs only on Linux, and this computer runs %s.", osName(f.OS)))
		return d.decision()
	}

	// GPUs. A vendor whose detection failed can't be checked, so it fails.
	vendors := make([]string, 0, len(f.GPUs.Errors))
	for v := range f.GPUs.Errors {
		vendors = append(vendors, v)
	}
	sort.Strings(vendors)
	for _, v := range vendors {
		d.add(ReasonGPUDetectionFailed,
			fmt.Sprintf("Detecting the %s GPUs failed, so they can't be checked.", vendorName(v)))
	}

	type hostDriver struct {
		v    version
		text string
	}
	var drivers []hostDriver // readable NVIDIA driver versions on this computer
	hasNVIDIA := false
	for _, g := range f.GPUs.GPUs {
		if g.Vendor != "nvidia" {
			d.add(ReasonGPUNotNVIDIA,
				fmt.Sprintf("%s GPU %q: gVisor's GPU support is NVIDIA only.", vendorName(g.Vendor), g.Name))
			continue
		}
		hasNVIDIA = true
		fam, onList := familyOf(g.Name, tested)
		if !onList {
			d.add(ReasonGPUNotTested,
				fmt.Sprintf("NVIDIA GPU %q isn't on the NETTRADES tested list for gVisor.", g.Name))
		}
		v, ok := parseVersion(g.Driver)
		if !ok {
			d.add(ReasonDriverUnknown,
				fmt.Sprintf("NVIDIA GPU %q: the driver version %q can't be read.", g.Name, g.Driver))
			continue
		}
		if onList && !fam.hasDriver(v) {
			d.add(ReasonDriverNotTested,
				fmt.Sprintf("NVIDIA GPU %q: driver %s hasn't been tested with the %s family.", g.Name, g.Driver, fam.Family))
		}
		drivers = append(drivers, hostDriver{v, g.Driver})
	}

	// runsc, and the driver versions it accepts.
	switch {
	case f.Runsc.Path == "":
		d.add(ReasonRunscMissing,
			"gVisor (runsc) isn't installed in either of the system directories the daemon checks.")
	case f.Runsc.Untrusted != "":
		d.add(ReasonRunscUntrusted,
			fmt.Sprintf("The installed runsc can't be trusted: %s.", f.Runsc.Untrusted))
	case hasNVIDIA && f.Runsc.DriversErr != "":
		d.add(ReasonRunscDriversUnreadable,
			"The NVIDIA driver versions runsc supports can't be read. Run `runsc nvproxy list-supported-drivers` to see why.")
	case hasNVIDIA:
		for _, h := range drivers {
			if !listed(f.Runsc.SupportedDrivers, h.v) {
				d.add(ReasonDriverNotInRunsc,
					fmt.Sprintf("The installed runsc doesn't support NVIDIA driver %s.", h.text))
			}
		}
	}

	if !f.Dedicated {
		d.add(ReasonNotDedicated,
			"Your organisation hasn't marked this computer as dedicated to computing. Computers people use are never sold.")
	}
	switch {
	case !f.TPM.Version2:
		d.add(ReasonNoTPM2, "No TPM 2.0 was found, so measured boot can't verify this computer.")
	case !f.TPM.MeasuredBootLog:
		d.add(ReasonNoMeasuredBoot, "No boot measurement log was found, so measured boot can't verify this computer.")
	}
	return d.decision()
}

// decider collects failed rules in order, each one once.
type decider struct {
	reasons []Reason
	seen    map[Reason]bool
}

func (d *decider) add(code, message string) {
	r := Reason{Code: code, Message: message, Permanent: permanentReasons[code]}
	if d.seen == nil {
		d.seen = map[Reason]bool{}
	}
	if d.seen[r] {
		return
	}
	d.seen[r] = true
	d.reasons = append(d.reasons, r)
}

func (d *decider) decision() Decision {
	supported := true
	for _, r := range d.reasons {
		if r.Permanent {
			supported = false
		}
	}
	return Decision{CanSell: len(d.reasons) == 0, Supported: supported, Reasons: d.reasons}
}

// version is an NVIDIA driver version as numbers. runsc prints each field
// padded to two digits ("570.172.08") and nvidia-smi may not ("570.172.8"),
// so versions are compared as numbers, never as text. A version has two or
// three fields of digits only; anything else can't be read.
type version [3]int

func parseVersion(s string) (version, bool) {
	parts := strings.Split(s, ".")
	if len(parts) < 2 || len(parts) > 3 {
		return version{}, false
	}
	var v version
	for i, p := range parts {
		if p == "" || len(p) > 6 {
			return version{}, false
		}
		n := 0
		for _, r := range p {
			if r < '0' || r > '9' {
				return version{}, false
			}
			n = n*10 + int(r-'0')
		}
		v[i] = n
	}
	return v, true
}

// listed reports whether v is one of the versions in list.
func listed(list []string, v version) bool {
	for _, s := range list {
		if w, ok := parseVersion(s); ok && w == v {
			return true
		}
	}
	return false
}

func osName(goos string) string {
	switch goos {
	case "windows":
		return "Windows"
	case "darwin":
		return "macOS"
	}
	return goos
}

func vendorName(vendor string) string {
	switch vendor {
	case "nvidia":
		return "NVIDIA"
	case "amd":
		return "AMD"
	case "intel":
		return "Intel"
	case "apple":
		return "Apple"
	}
	return vendor
}
