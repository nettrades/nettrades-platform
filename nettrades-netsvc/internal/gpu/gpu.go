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
	"sync"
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
	// Display says whether the GPU drives a display, where the vendor tool
	// reports it (nvidia-smi display_active): DisplayOn, DisplayOff, or
	// "" when unknown. Used for the host safety GPU memory reserve.
	Display string `json:"display,omitempty"`
}

// Values of Info.Display.
const (
	DisplayOn  = "on"
	DisplayOff = "off"
)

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

// Detect queries every provider concurrently and merges the results. Order
// is stable (vendor, then index) so the Launcher does not see devices
// reshuffle. A provider that does not answer before ctx ends is reported in
// Errors rather than blocking the response.
func Detect(ctx context.Context, providers []Provider) Result {
	type answer struct {
		name  string
		infos []Info
		err   error
	}
	ch := make(chan answer, len(providers))
	for _, p := range providers {
		go func(p Provider) {
			infos, err := p.Query(ctx)
			ch <- answer{p.Name(), infos, err}
		}(p)
	}
	res := Result{GPUs: []Info{}}
	pending := map[string]bool{}
	for _, p := range providers {
		pending[p.Name()] = true
	}
	for range providers {
		select {
		case a := <-ch:
			delete(pending, a.name)
			if a.err != nil {
				res.addErr(a.name, a.err.Error())
				continue
			}
			res.GPUs = append(res.GPUs, a.infos...)
		case <-ctx.Done():
			for n := range pending {
				res.addErr(n, "timed out")
			}
			goto done
		}
	}
done:
	sort.SliceStable(res.GPUs, func(i, j int) bool {
		if res.GPUs[i].Vendor != res.GPUs[j].Vendor {
			return res.GPUs[i].Vendor < res.GPUs[j].Vendor
		}
		return res.GPUs[i].Index < res.GPUs[j].Index
	})
	return res
}

func (r *Result) addErr(name, msg string) {
	if r.Errors == nil {
		r.Errors = map[string]string{}
	}
	r.Errors[name] = msg
}

// HasOffloadGPU reports whether llama.cpp can usefully offload layers: a
// discrete GPU with known VRAM, or Apple Silicon (Metal, unified memory).
// An integrated Intel GPU with unknown VRAM does not count.
func (r Result) HasOffloadGPU() bool {
	for _, g := range r.GPUs {
		if g.Vendor == "apple" {
			return true
		}
		if !g.Unified && g.VRAMTotalMiB > 0 {
			return true
		}
	}
	return false
}

// Cache serves GET /v1/gpus. Vendor tools are slow (nvidia-smi can take
// hundreds of milliseconds), so one Detect result is reused for TTL and each
// Detect is capped at Timeout. Concurrent callers share one Detect.
type Cache struct {
	Providers []Provider
	TTL       time.Duration
	Timeout   time.Duration
	Now       func() time.Time

	mu    sync.Mutex
	at    time.Time
	res   Result
	valid bool
}

func (c *Cache) Get(ctx context.Context) Result {
	now := time.Now
	if c.Now != nil {
		now = c.Now
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.valid && now().Sub(c.at) < c.TTL {
		return c.res
	}
	ctx, cancel := context.WithTimeout(ctx, c.Timeout)
	defer cancel()
	c.res, c.at, c.valid = Detect(ctx, c.Providers), now(), true
	return c.res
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
