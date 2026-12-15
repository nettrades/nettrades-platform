// =============================================================================
// FILE: nettrades-netsvc/internal/gpu/gpu.go
// PURPOSE:
//   GPU / VRAM telemetry for the Node daemon (issue #70, ADR-030).
//
//   A Provider reports the GPUs of ONE vendor. Detect() asks every provider
//   and merges the answers, so a heterogeneous box (an NVIDIA card next to an
//   AMD card) is reported as one list. A provider that is not applicable on
//   this machine (tool not installed, no devices) returns an empty slice and
//   a nil error; an error means "the tool is there but its output could not
//   be understood", and Detect() records it instead of hiding it.
//
//   NOTE ON IMPLEMENTATION: ADR-030 names NVML and IOKit. Both need cgo or a
//   third-party binding. This package deliberately uses the vendor command
//   line tools instead (nvidia-smi, rocm-smi, system_profiler) and sysfs, so
//   the daemon stays a static, cgo-free binary that cross-compiles from one
//   host. The parsers are pure functions over bytes so they are unit-tested
//   without any GPU. Swapping a provider for a native binding later does not
//   change the Provider interface.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package gpu

import (
	"context"
	"os/exec"
	"sort"
	"time"
)

// Info is one GPU as reported to the Launcher over GET /v1/gpus.
type Info struct {
	Vendor       string  `json:"vendor"` // nvidia | amd | intel | apple
	Index        int     `json:"index"`  // index within the vendor
	Name         string  `json:"name"`
	VRAMTotalMiB int64   `json:"vram_total_mib"`
	VRAMFreeMiB  int64   `json:"vram_free_mib"` // -1 when the vendor tool cannot report it
	UtilPercent  int     `json:"util_percent"`  // -1 when unknown
	TempC        float64 `json:"temp_c"`        // -1 when unknown
	Unified      bool    `json:"unified_memory"`
	Driver       string  `json:"driver,omitempty"`
}

// Provider reports the GPUs of one vendor.
type Provider interface {
	Name() string
	Query(ctx context.Context) ([]Info, error)
}

// Runner runs an external command and returns its stdout. It is an interface
// so tests can feed canned tool output.
type Runner interface {
	Run(ctx context.Context, name string, args ...string) ([]byte, error)
}

// ExecRunner is the production Runner. Arguments are always an array; nothing
// is ever passed through a shell.
type ExecRunner struct{ Timeout time.Duration }

func (r ExecRunner) Run(ctx context.Context, name string, args ...string) ([]byte, error) {
	t := r.Timeout
	if t == 0 {
		t = 10 * time.Second
	}
	ctx, cancel := context.WithTimeout(ctx, t)
	defer cancel()
	return exec.CommandContext(ctx, name, args...).Output()
}

// Result is what Detect returns: the merged GPUs plus per-provider problems.
type Result struct {
	GPUs   []Info            `json:"gpus"`
	Errors map[string]string `json:"errors,omitempty"`
}

// Detect queries every provider and merges the results. Order is stable
// (vendor, then index) so the Launcher does not see devices reshuffle.
func Detect(ctx context.Context, providers []Provider) Result {
	res := Result{GPUs: []Info{}}
	for _, p := range providers {
		infos, err := p.Query(ctx)
		if err != nil {
			if res.Errors == nil {
				res.Errors = map[string]string{}
			}
			res.Errors[p.Name()] = err.Error()
			continue
		}
		res.GPUs = append(res.GPUs, infos...)
	}
	sort.SliceStable(res.GPUs, func(i, j int) bool {
		if res.GPUs[i].Vendor != res.GPUs[j].Vendor {
			return res.GPUs[i].Vendor < res.GPUs[j].Vendor
		}
		return res.GPUs[i].Index < res.GPUs[j].Index
	})
	return res
}

// DefaultProviders is the production provider set for this OS.
func DefaultProviders() []Provider {
	r := ExecRunner{}
	return []Provider{
		NewNvidia(r),
		NewAMD(r),
		NewIntel("/sys/class/drm"),
		NewApple(r),
	}
}
