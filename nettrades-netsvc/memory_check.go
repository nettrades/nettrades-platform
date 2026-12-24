// =============================================================================
// FILE: nettrades-netsvc/memory_check.go
// PURPOSE:
//
//	The daemon's memory check before a model loads (issue #102). It gathers
//	the figures internal/admission decides from:
//	  - the engine's arguments: whether layers go on the GPUs (--fit) or
//	    stay on the CPU (-ngl 0), and the --fit-target reserve;
//	  - each GPU's free memory, from the cached GPU detection;
//	  - free system memory now (hostsafety.AvailableRAM, no swap) and the
//	    engine's allowance (hostsafety.MemoryCapBytes);
//	  - the model file's size and its KV cache at the minimum and the full
//	    context, from the GGUF metadata;
//	  - the same for the model being swapped out, whose memory is released;
//	  - the setting in force (policy: the stricter of the person's and the
//	    Coordinator's).
//	The engine asks it before every load and swap (engine.Config.Admit), and
//	GET /v1/models/fit asks it without loading.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package main

import (
	"context"
	"fmt"
	"os"
	"strconv"
	"strings"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/admission"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gguf"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

// llamaDefaultFitTarget is llama.cpp's --fit-target default, in MiB.
const llamaDefaultFitTarget = 1024

// engineMemoryArgs reads the llama-server arguments: whether layers may go
// on the GPUs (anything but a GPU layer count of 0), and the --fit-target
// reserve in MiB (llama.cpp's default when not given).
func engineMemoryArgs(args []string) (offload bool, reserveMiB int64) {
	offload, reserveMiB = true, llamaDefaultFitTarget
	value := func(i int) (string, bool) {
		if k, v, ok := strings.Cut(args[i], "="); ok && strings.HasPrefix(k, "-") {
			return v, true
		}
		if i+1 < len(args) {
			return args[i+1], true
		}
		return "", false
	}
	for i, a := range args {
		name, _, _ := strings.Cut(a, "=")
		switch name {
		case "-ngl", "--n-gpu-layers", "--gpu-layers":
			if v, ok := value(i); ok && v == "0" {
				offload = false
			}
		case "--fit-target":
			if v, ok := value(i); ok {
				if n, err := strconv.ParseInt(v, 10, 64); err == nil && n >= 0 {
					reserveMiB = n
				}
			}
		}
	}
	return offload, reserveMiB
}

// memoryCheck holds what the check reads; each source is a function so
// tests can give fixed figures.
type memoryCheck struct {
	gpus      func(context.Context) gpu.Result
	setting   func() string // the setting in force
	offload   bool
	reserve   int64
	available func() uint64 // free system memory now, 0 when unknown
	capBytes  uint64        // the engine's system-memory allowance
	info      func(path string) (gguf.Info, error)
	logf      func(string, ...any)
}

// modelMemory is a model file's size and its KV cache at the minimum and
// at its own context. 0 for what can't be read: a file whose metadata
// can't be read still counts its size, without a KV cache.
func (c *memoryCheck) modelMemory(path string) (size, kvMin, kvFull uint64) {
	st, err := os.Stat(path)
	if err != nil || st.Size() <= 0 {
		return 0, 0, 0
	}
	size = uint64(st.Size())
	info, err := c.info(path)
	if err != nil {
		return size, 0, 0
	}
	ctx := uint64(admission.MinContext)
	if info.ContextLength > 0 && info.ContextLength < ctx {
		ctx = info.ContextLength
	}
	return size, info.KVBytes(ctx), info.KVBytes(0)
}

// result is the check for loading path, replacing releasing ("" if none).
func (c *memoryCheck) result(ctx context.Context, path, releasing string) admission.Result {
	in := admission.Input{
		Setting:        c.setting(),
		Offload:        c.offload,
		ReserveMiB:     c.reserve,
		SystemCapBytes: c.capBytes,
	}
	in.ModelBytes, in.KVMinBytes, in.KVFullBytes = c.modelMemory(path)
	if releasing != "" {
		size, kv, _ := c.modelMemory(releasing)
		in.ReleasingBytes = size + kv
	}
	if admission.Known(in.Setting) == admission.Off {
		return admission.Check(in)
	}
	for _, g := range c.gpus(ctx).GPUs {
		in.GPUs = append(in.GPUs, admission.GPU{
			Name:    fmt.Sprintf("%s GPU %d (%s)", g.Vendor, g.Index, g.Name),
			FreeMiB: g.VRAMFreeMiB,
			Unified: g.Unified,
		})
	}
	in.SystemFreeBytes = c.available()
	return admission.Check(in)
}

// admit is engine.Config.Admit: an error refuses the load.
func (c *memoryCheck) admit(ctx context.Context, path, releasing string) error {
	r := c.result(ctx, path, releasing)
	if c.logf != nil {
		switch r.Verdict {
		case admission.NotChecked:
			c.logf("memory check not run for %s: %s", path, r.Reason)
		case admission.ShorterContext, admission.Refused:
			c.logf("memory check for %s: %s: %s", path, r.Verdict, r.Reason)
		}
	}
	return r.Err()
}
