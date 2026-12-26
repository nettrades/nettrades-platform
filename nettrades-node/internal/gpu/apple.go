package gpu

import (
	"context"
	"encoding/json"
	"fmt"
	"runtime"
	"strconv"
	"strings"
)

// AppleProvider reports Apple Silicon. The GPU shares unified memory with the
// CPU, so "VRAM" is the share of system RAM that Metal may use. Without the
// IOKit binding, the usable share is approximated as the system RAM total
// (hw.memsize) and free is reported as unknown (-1).
type AppleProvider struct{ run Runner }

func NewApple(r Runner) *AppleProvider { return &AppleProvider{run: r} }

func (p *AppleProvider) Name() string { return "apple" }

func (p *AppleProvider) Query(ctx context.Context) ([]Info, error) {
	if _, isExec := p.run.(ExecRunner); isExec && runtime.GOOS != "darwin" {
		return nil, nil
	}
	sp, err := p.run.Run(ctx, "system_profiler", "SPDisplaysDataType", "-json")
	if err != nil {
		return nil, fmt.Errorf("system_profiler: %w", err)
	}
	mem, err := p.run.Run(ctx, "sysctl", "-n", "hw.memsize")
	if err != nil {
		return nil, fmt.Errorf("sysctl hw.memsize: %w", err)
	}
	return ParseSystemProfiler(sp, mem)
}

// ParseSystemProfiler parses `system_profiler SPDisplaysDataType -json` and
// `sysctl -n hw.memsize`. Only entries whose model starts with "Apple" are
// reported (Intel Macs with discrete AMD GPUs are not unified-memory).
func ParseSystemProfiler(spJSON, memsize []byte) ([]Info, error) {
	var doc struct {
		Displays []struct {
			Name  string `json:"sppci_model"`
			Cores string `json:"sppci_cores"`
		} `json:"SPDisplaysDataType"`
	}
	if err := json.Unmarshal(spJSON, &doc); err != nil {
		return nil, fmt.Errorf("parse system_profiler json: %w", err)
	}
	total := int64(-1)
	if n, err := strconv.ParseInt(strings.TrimSpace(string(memsize)), 10, 64); err == nil {
		total = n / (1 << 20)
	}
	var out []Info
	i := 0
	for _, d := range doc.Displays {
		if !strings.HasPrefix(d.Name, "Apple") {
			continue
		}
		out = append(out, Info{
			Vendor: "apple", Index: i, Name: d.Name,
			VRAMTotalMiB: total, VRAMFreeMiB: -1, UtilPercent: -1, TempC: -1, Unified: true,
		})
		i++
	}
	return out, nil
}
