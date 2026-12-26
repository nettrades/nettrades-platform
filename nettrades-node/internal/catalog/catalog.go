// =============================================================================
// FILE: nettrades-node/internal/catalog/catalog.go
// PURPOSE:
//   The models NETTRADES has tested, for a computer without a screen
//   (issue #673): "nettrades-node get" downloads one of them.
//
//   The list is launcher/model-catalog.json, the same file the Launcher reads.
//   build-node-bundle.sh and install-node.sh put it beside the program. Each
//   model has a pinned SHA-256, which the daemon checks after the download.
//
//   Recommend picks the model for this computer by the rules of the Launcher
//   (launcher/first-run.js, launcher/model-fit.js). testdata/choices.json
//   holds computers and the model each of them gets: the tests of both sides
//   read it, so the two can't come apart.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package catalog

import (
	"encoding/json"
	"fmt"
	"os"
	"regexp"
	"strings"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// File is the list's name in the program's folder.
const File = "model-catalog.json"

const (
	mib = 1 << 20
	gib = 1 << 30
	// What a model needs beside its weights (vram-admission.js HEADROOM_MIB),
	// and what each graphics card keeps for the screen and the engine.
	headroomMiB   = 1024
	gpuReserveMiB = 1024
	// The most a model may read for each word of an answer and still be about
	// as quick as a person reads.
	cpuReadLimit     = 3 * gib
	unifiedReadLimit = 8 * gib
	// What stays free on the drive after a download.
	diskKept = 1 * gib
	// The choice when the graphics card can't be read.
	fallback = "qwen3.5-2b"
)

// Model is one entry of the list. Short is the name a person types; it is
// also the name scripts/download-model.sh uses.
type Model struct {
	Short       string            `json:"docker"`
	Name        string            `json:"name"`
	Maker       string            `json:"maker"`
	Licence     string            `json:"licence"`
	About       string            `json:"about"`
	Recommended bool              `json:"recommended"`
	Repo        string            `json:"repo"`
	Filename    string            `json:"filename"`
	Commits     map[string]string `json:"commits"`
	SHA256      string            `json:"sha256"`
	Size        int64             `json:"approx_size_bytes"`
	ReadBytes   int64             `json:"read_bytes"`
	TableBytes  int64             `json:"table_bytes"`
}

var (
	digestRE = regexp.MustCompile(`^[0-9a-f]{64}$`)
	commitRE = regexp.MustCompile(`^[0-9a-f]{40}$`)
	repoRE   = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$`)
)

// sites are where a model can be downloaded, by the name in "commits".
var sites = map[string]string{
	"huggingface": "https://huggingface.co/%s/resolve/%s/%s",
	"modelscope":  "https://www.modelscope.cn/models/%s/resolve/%s/%s",
}

// Load reads the list. An entry that isn't complete is an error: a model
// without a digest must never be downloaded without a question.
func Load(path string) ([]Model, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("the list of models can't be read: %w", err)
	}
	var list []Model
	if err := json.Unmarshal(b, &list); err != nil {
		return nil, fmt.Errorf("the list of models %s is damaged: %w", path, err)
	}
	for _, m := range list {
		if m.Short == "" || m.Size <= 0 || !digestRE.MatchString(m.SHA256) || !repoRE.MatchString(m.Repo) ||
			!engine.ValidModelName(m.Filename) || !commitRE.MatchString(m.Commits["huggingface"]) || !commitRE.MatchString(m.Commits["modelscope"]) {
			return nil, fmt.Errorf("the list of models %s has an entry that isn't complete: %q", path, m.Name)
		}
	}
	return list, nil
}

// Find returns the model with this short name, name or file name.
func Find(list []Model, name string) (Model, bool) {
	for _, m := range list {
		if strings.EqualFold(name, m.Short) || strings.EqualFold(name, m.Name) || strings.EqualFold(name, m.Filename) {
			return m, true
		}
	}
	return Model{}, false
}

// URL is where the model's file is on a site ("huggingface", "modelscope").
func (m Model) URL(site string) (string, error) {
	f, ok := sites[site]
	if !ok {
		return "", fmt.Errorf("unknown site %q: huggingface or modelscope", site)
	}
	return fmt.Sprintf(f, m.Repo, m.Commits[site], m.Filename), nil
}

// reads is how many bytes the model reads for each word of an answer.
func (m Model) reads() int64 {
	if m.ReadBytes > 0 {
		return m.ReadBytes
	}
	return m.Size - m.TableBytes
}

// Recommend returns the best model for a computer, and why. ok is false when
// even the smallest may not fit, or the drive has no room for it. freeDisk
// below zero: not known, and not looked at.
func Recommend(list []Model, gpus gpu.Result, ram uint64, freeDisk int64) (m Model, why string, ok bool) {
	var able []Model
	for _, e := range list {
		if e.Recommended {
			able = append(able, e)
		}
	}
	if len(able) == 0 {
		return Model{}, "the list has no recommended model", false
	}
	if len(gpus.GPUs) == 0 && len(gpus.Errors) > 0 {
		m, found := Find(able, fallback)
		if !found {
			m = able[0]
		}
		return m, "the graphics card can't be read, so this is a small one", true
	}
	need, memory := measure(gpus, ram)
	var fitting []Model
	for _, e := range able {
		if need(e) {
			fitting = append(fitting, e)
		}
	}
	if len(fitting) == 0 {
		return able[0], "even the smallest model may not fit in " + memory, false
	}
	for i := len(fitting) - 1; i >= 0; i-- {
		if freeDisk < 0 || fitting[i].Size+diskKept <= freeDisk {
			return fitting[i], "the best of our models for " + memory, true
		}
	}
	return fitting[0], fmt.Sprintf("the drive has too little room: %.1f GB free", float64(freeDisk)/gib), false
}

// measure returns whether a model runs well here, and the memory it is
// measured against in words.
func measure(gpus gpu.Result, ram uint64) (func(Model) bool, string) {
	var total int64
	cards, unified := 0, false
	for _, g := range gpus.GPUs {
		if g.Vendor != "apple" && (g.Unified || g.VRAMTotalMiB <= 0) {
			continue // shares the ordinary memory, like no card at all
		}
		cards++
		total += max(0, g.VRAMTotalMiB)
		unified = unified || g.Vendor == "apple" || g.Unified
	}
	half := int64(ram / 2)
	needMiB := func(bytes int64) int64 { return (bytes+mib-1)/mib + headroomMiB }
	ramGB := float64(ram) / gib
	switch {
	case cards == 0:
		return func(m Model) bool { return needMiB(m.Size) <= half/mib && m.reads() <= cpuReadLimit },
			fmt.Sprintf("this computer's processor and %.1f GB of memory", ramGB)
	case unified:
		budget := int64(ram) / mib * 3 / 4
		return func(m Model) bool { return needMiB(m.Size) <= budget && m.reads() <= unifiedReadLimit },
			fmt.Sprintf("this computer's %.1f GB of shared memory", ramGB)
	default:
		budget := total - gpuReserveMiB*int64(cards)
		return func(m Model) bool { return needMiB(m.Size-m.TableBytes) <= budget && m.TableBytes <= half },
			fmt.Sprintf("%.1f GB of graphics memory", float64(total)/1024)
	}
}
