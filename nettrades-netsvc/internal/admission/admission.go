// =============================================================================
// FILE: nettrades-netsvc/internal/admission/admission.go
// PURPOSE:
//
//	The memory check made before the NODE loads a model (issue #102). A model
//	that can't fit in the memory the engine may use would fail part-way
//	through loading, or push the computer into swap and make it unusable, so
//	the daemon refuses it first, with the figures, and the Launcher and
//	applications using the local API get the same answer.
//
//	The engine starts llama-server with --fit, which puts on the GPUs what
//	fits there (leaving --fit-target MiB free on each) and the rest in
//	system memory. So the check counts both, with one reserve, not two:
//
//	  available = Σ over GPUs max(0, free VRAM − reserve)
//	            + min(free system memory, host-safety allowance)
//	  needed    = model file size + KV cache at the minimum context
//
//	- The reserve is the --fit-target value (internal/hostsafety); there is
//	  no extra headroom on top of it. The host-safety allowance is the
//	  system-memory headroom.
//	- Swap is never counted: a model that needs swap is too slow to use.
//	- With unified memory (Apple silicon) the GPU's memory is the system
//	  memory, counted once.
//	- When the engine runs on the CPU only (-ngl 0), GPUs don't count.
//	- The memory of a model being swapped out counts as available, because
//	  it is released before the new one loads.
//	- Only a measured shortfall is refused. When a figure can't be read,
//	  the check doesn't run and says so ("not_checked"): a telemetry
//	  failure never stops a model from loading.
//	- A model that fits only with a context shorter than its own loads, and
//	  the verdict says so ("shorter_context"): --fit shortens the context.
//
//	Settings (policy.Settings.MemoryCheck, and the Coordinator's NODE
//	policy; the stricter of the two wins):
//	  strict    GPU memory only (unified memory counts as GPU memory);
//	  balanced  GPU and system memory, as above (the default);
//	  off       no check.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package admission

import (
	"fmt"
	"strings"
)

// Settings.
const (
	Off      = "off"
	Balanced = "balanced"
	Strict   = "strict"
)

// Verdicts.
const (
	Fits           = "fits"
	ShorterContext = "shorter_context"
	Refused        = "refused"
	NotChecked     = "not_checked"
)

// MinContext is the smallest context --fit shortens to (--fit-ctx), and
// the context the KV cache is estimated at for "needed".
const MinContext = 4096

func rank(s string) int {
	switch s {
	case Off:
		return 0
	case Strict:
		return 2
	default:
		return 1
	}
}

// Known is s when it is one of the three settings, else "" (unset).
func Known(s string) string {
	switch s {
	case Off, Balanced, Strict:
		return s
	}
	return ""
}

// Stricter is the stricter of two settings; "" (unset) loses to either.
func Stricter(a, b string) string {
	a, b = Known(a), Known(b)
	switch {
	case a == "":
		return b
	case b == "":
		return a
	case rank(a) >= rank(b):
		return a
	}
	return b
}

// Looser reports whether a is looser than b (both set).
func Looser(a, b string) bool { return rank(Known(a)) < rank(Known(b)) }

// GPU is one GPU's free memory as the vendor tool reports it.
type GPU struct {
	Name    string `json:"name"`
	FreeMiB int64  `json:"free_mib"` // -1: unknown
	Unified bool   `json:"unified_memory,omitempty"`
}

// Input is what the check needs.
type Input struct {
	Setting string
	// Offload: the engine puts layers on GPUs (--fit); false means -ngl 0.
	Offload bool
	GPUs    []GPU
	// ReserveMiB is the --fit-target value: MiB left free on each GPU.
	ReserveMiB int64
	// SystemFreeBytes is the memory free now, without swap (0: unknown).
	SystemFreeBytes uint64
	// SystemCapBytes is the host-safety allowance (0: no cap known).
	SystemCapBytes uint64
	ModelBytes     uint64
	// KVMinBytes is the KV cache at MinContext, KVFullBytes at the model's
	// own context (0: unknown).
	KVMinBytes  uint64
	KVFullBytes uint64
	// ReleasingBytes is what the model being swapped out uses.
	ReleasingBytes uint64
}

// Result is the verdict with the figures it was made from.
type Result struct {
	Verdict string `json:"verdict"`
	Setting string `json:"setting"`
	// Reason explains a refusal or why the check didn't run.
	Reason                 string `json:"reason,omitempty"`
	NeededBytes            uint64 `json:"needed_bytes"`
	NeededFullContextBytes uint64 `json:"needed_full_context_bytes,omitempty"`
	AvailableBytes         uint64 `json:"available_bytes"`
	GPUs                   []GPU  `json:"gpus"`
	ReserveMiB             int64  `json:"reserve_mib"`
	SystemFreeBytes        uint64 `json:"system_free_bytes"`
	SystemAllowanceBytes   uint64 `json:"system_allowance_bytes"`
	ReleasingBytes         uint64 `json:"releasing_bytes,omitempty"`
}

// Refused reports whether the model must not be loaded.
func (r Result) Refused() bool { return r.Verdict == Refused }

// RefusedError is the error for a refused model; it carries the figures.
type RefusedError struct{ Result Result }

func (e *RefusedError) Error() string { return e.Result.Reason }

// Err is a *RefusedError for a refusal, nil otherwise.
func (r Result) Err() error {
	if !r.Refused() {
		return nil
	}
	return &RefusedError{Result: r}
}

// GiB formats bytes as GiB with one decimal.
func GiB(b uint64) string { return fmt.Sprintf("%.1f GiB", float64(b)/float64(1<<30)) }

// Check decides whether a model can be loaded.
func Check(in Input) Result {
	setting := Known(in.Setting)
	if setting == "" {
		setting = Balanced
	}
	r := Result{
		Verdict:        NotChecked,
		Setting:        setting,
		GPUs:           in.GPUs,
		ReserveMiB:     in.ReserveMiB,
		ReleasingBytes: in.ReleasingBytes,
	}
	if r.GPUs == nil {
		r.GPUs = []GPU{}
	}
	if setting == Off {
		r.Reason = "the memory check is switched off"
		return r
	}
	if in.ModelBytes == 0 {
		r.Reason = "the model's size could not be read"
		return r
	}
	r.NeededBytes = in.ModelBytes + in.KVMinBytes
	if in.KVFullBytes > in.KVMinBytes {
		r.NeededFullContextBytes = in.ModelBytes + in.KVFullBytes
	}

	// GPU memory above the reserve, for the GPUs the engine uses.
	var gpuBytes uint64
	unified := false
	if in.Offload {
		for _, g := range in.GPUs {
			if g.Unified {
				unified = true
				continue
			}
			if g.FreeMiB < 0 {
				r.Reason = "the free memory of " + g.Name + " could not be read"
				return r
			}
			if free := g.FreeMiB - in.ReserveMiB; free > 0 {
				gpuBytes += uint64(free) << 20
			}
		}
	}

	// System memory: what is free now, up to the host-safety allowance.
	sysBytes := in.SystemFreeBytes
	if in.SystemCapBytes > 0 && sysBytes > in.SystemCapBytes {
		sysBytes = in.SystemCapBytes
	}
	r.SystemFreeBytes, r.SystemAllowanceBytes = in.SystemFreeBytes, in.SystemCapBytes
	needSystem := setting == Balanced || unified
	if needSystem && in.SystemFreeBytes == 0 {
		r.Reason = "free system memory could not be read"
		return r
	}

	switch {
	case setting == Strict && unified:
		// Unified memory is the GPU's memory.
		r.AvailableBytes = sysBytes
	case setting == Strict:
		if !in.Offload || len(in.GPUs) == 0 {
			r.Verdict = Refused
			r.Reason = "the memory check is set to Strict (GPU memory only), and the engine runs on the CPU on this computer: no model can be loaded. Choose Balanced to use system memory."
			return r
		}
		r.AvailableBytes = gpuBytes
	default:
		r.AvailableBytes = gpuBytes + sysBytes
	}
	r.AvailableBytes += in.ReleasingBytes

	switch {
	case r.NeededBytes > r.AvailableBytes:
		r.Verdict = Refused
		r.Reason = refusal(r, setting)
	case r.NeededFullContextBytes > r.AvailableBytes:
		r.Verdict = ShorterContext
		r.Reason = fmt.Sprintf("loads with a shorter context than the model's own: its full context needs about %s, and %s is available", GiB(r.NeededFullContextBytes), GiB(r.AvailableBytes))
	default:
		r.Verdict = Fits
	}
	return r
}

func refusal(r Result, setting string) string {
	var b strings.Builder
	fmt.Fprintf(&b, "this model needs about %s of memory and %s is available", GiB(r.NeededBytes), GiB(r.AvailableBytes))
	if setting == Strict {
		b.WriteString(" on the GPUs (the memory check is set to Strict: GPU memory only)")
	} else {
		b.WriteString(" (GPU memory above the reserve, plus system memory up to the engine's allowance; swap is not used)")
	}
	b.WriteString(": close other programs, or choose a smaller model")
	return b.String()
}
