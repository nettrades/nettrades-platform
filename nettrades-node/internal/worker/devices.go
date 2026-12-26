// =============================================================================
// FILE: nettrades-node/internal/worker/devices.go
// PURPOSE:
//
//	Which graphics cards rpc-server itself can use, and one process for each.
//
//	rpc-server names its devices by backend: CUDA0, ROCm0, SYCL0, Vulkan0.
//	Asked for a device it doesn't have, it prints those it has and ends
//	without opening a port:
//
//	  Vulkan0: AMD Radeon RX 6700 XT (RADV NAVI22) (12272 MiB, 12100 MiB free)
//
//	So the ready-made rpc-server (Vulkan, for every maker's cards) and one
//	that was compiled for a card (CUDA, ROCm, SYCL) are used the same way.
//	A build with both lists a card twice: the maker's own backend goes first,
//	because it is faster, and the card is not offered a second time.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package worker

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// Device is one graphics card as rpc-server names it.
type Device struct {
	ID       string // for -d: "CUDA0", "Vulkan1"
	Name     string // "NVIDIA GeForce RTX 5070 Ti"
	TotalMiB int64
}

// vendorOf is the maker whose own backend this is; "" for Vulkan.
var vendorOf = map[string]string{"CUDA": "nvidia", "ROCm": "amd", "SYCL": "intel", "MTL": "apple", "Vulkan": ""}

// "  Vulkan0: AMD Radeon RX 6700 XT (RADV NAVI22) (12272 MiB, 12100 MiB free)"
var deviceLine = regexp.MustCompile(`^\s*([A-Za-z]+)(\d+): (.+) \((\d+) MiB, \d+ MiB free\)\s*$`)

// listTimeout is long enough for the first start of a graphics driver.
const listTimeout = 60 * time.Second

// Find is the graphics cards rpc-server can use. It is an error when the
// computer has one that rpc-server can't use.
func Find(ctx context.Context, bin string, prepare func(*exec.Cmd), gpus []gpu.Info) ([]Device, error) {
	devs, err := Devices(ctx, bin, prepare)
	if err != nil {
		return nil, err
	}
	return devs, checkFound(devs, gpus)
}

// Devices asks rpc-server which graphics cards it can use. prepare (from
// AccountFor, may be nil) runs it under the account that rpc-server gets: a
// card that this account may not open isn't one it can use.
func Devices(ctx context.Context, bin string, prepare func(*exec.Cmd)) ([]Device, error) {
	ctx, cancel := context.WithTimeout(ctx, listTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, bin, "-d", "list")
	cmd.WaitDelay = time.Second
	if prepare != nil {
		prepare(cmd)
	}
	var out, errOut bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errOut
	err := cmd.Run()
	var exit *exec.ExitError
	if ctx.Err() != nil || (err != nil && !errors.As(err, &exit)) {
		return nil, fmt.Errorf("worker: %s can't be asked for its graphics cards: %w", bin, errors.Join(err, ctx.Err()))
	}
	if !strings.Contains(errOut.String(), "available devices") {
		return nil, fmt.Errorf("worker: %s doesn't name its graphics cards: %s", bin, lastLine(errOut.String()))
	}
	return parseDevices(out.String()), nil
}

func lastLine(s string) string {
	lines := strings.Split(strings.TrimSpace(s), "\n")
	return strings.TrimSpace(lines[len(lines)-1])
}

// parseDevices reads the list, without the processor and other devices that
// aren't graphics cards, and with every card once.
func parseDevices(text string) []Device {
	var own, vulkan []Device
	served := map[string]bool{} // makers whose own backend is there
	for _, line := range strings.Split(text, "\n") {
		m := deviceLine.FindStringSubmatch(line)
		if m == nil {
			continue
		}
		vendor, known := vendorOf[m[1]]
		if !known {
			continue
		}
		total, _ := strconv.ParseInt(m[4], 10, 64)
		d := Device{ID: m[1] + m[2], Name: m[3], TotalMiB: total}
		if vendor == "" {
			vulkan = append(vulkan, d)
			continue
		}
		served[vendor] = true
		own = append(own, d)
	}
	for _, d := range vulkan {
		if !served[d.vendor()] {
			own = append(own, d)
		}
	}
	return own
}

// vendor is the maker of the card, in the words of gpu.Info.
func (d Device) vendor() string {
	if v := vendorOf[strings.TrimRight(d.ID, "0123456789")]; v != "" {
		return v
	}
	name := strings.ToLower(d.Name)
	for _, m := range []struct{ word, vendor string }{
		{"nvidia", "nvidia"}, {"amd", "amd"}, {"radeon", "amd"}, {"intel", "intel"}, {"apple", "apple"},
	} {
		if strings.Contains(name, m.word) {
			return m.vendor
		}
	}
	return ""
}

// cards pairs every device with what the maker's tool says about the card:
// the one with the same name, else the next one of the same maker. A card
// that no tool knows is described by rpc-server's own numbers.
func cards(devs []Device, gpus []gpu.Info) []gpu.Info {
	out := make([]gpu.Info, len(devs))
	used, found := make([]bool, len(gpus)), make([]bool, len(devs))
	for _, sameName := range []bool{true, false} {
		for i, d := range devs {
			for j, g := range gpus {
				if found[i] || used[j] || g.Vendor != d.vendor() {
					continue
				}
				if sameName && !strings.HasPrefix(strings.ToLower(d.Name), strings.ToLower(g.Name)) {
					continue
				}
				out[i], used[j], found[i] = g, true, true
			}
		}
	}
	for i, d := range devs {
		if !found[i] {
			out[i] = gpu.Info{Vendor: d.vendor(), Index: -1, Name: d.Name, VRAMTotalMiB: d.TotalMiB, VRAMFreeMiB: -1, UtilPercent: -1, TempC: -1}
		}
	}
	return out
}

// checkFound refuses to run on the processor when the computer has a card
// that rpc-server can't use: the Coordinator would give it work that takes
// many times longer than the person expects.
func checkFound(devs []Device, gpus []gpu.Info) error {
	if len(devs) > 0 {
		return nil
	}
	for _, g := range gpus {
		if g.Vendor == "nvidia" || g.Vendor == "amd" {
			return fmt.Errorf("worker: rpc-server can't use the graphics card %s: its driver has no Vulkan part, or doesn't let the account in. Install the maker's driver with Vulkan, or run install-node.sh again with --build", g.Name)
		}
	}
	return nil
}
