package gpu

import (
	"context"
	"encoding/csv"
	"fmt"
	"os/exec"
	"strconv"
	"strings"
)

// NvidiaProvider reads nvidia-smi (installed with the NVIDIA driver).
type NvidiaProvider struct {
	run Runner
	bin string
}

func NewNvidia(r Runner) *NvidiaProvider { return &NvidiaProvider{run: r, bin: "nvidia-smi"} }

func (p *NvidiaProvider) Name() string { return "nvidia" }

func (p *NvidiaProvider) Query(ctx context.Context) ([]Info, error) {
	if _, err := exec.LookPath(p.bin); err != nil {
		if _, isExec := p.run.(ExecRunner); isExec {
			return nil, nil // no driver installed: not an error
		}
	}
	out, err := p.run.Run(ctx, p.bin,
		"--query-gpu=index,name,memory.total,memory.free,utilization.gpu,temperature.gpu,driver_version,display_active",
		"--format=csv,noheader,nounits")
	if err != nil {
		return nil, fmt.Errorf("nvidia-smi: %w", err)
	}
	return ParseNvidiaSMI(out)
}

// ParseNvidiaSMI parses `--format=csv,noheader,nounits` output. Fields that
// nvidia-smi reports as "[N/A]" (common on laptops and in VMs) become -1.
// The eighth field, display_active ("Enabled"/"Disabled"), is optional so
// seven-field output (older fixtures and callers) still parses.
func ParseNvidiaSMI(b []byte) ([]Info, error) {
	txt := strings.TrimSpace(string(b))
	if txt == "" {
		return nil, nil
	}
	r := csv.NewReader(strings.NewReader(txt))
	r.TrimLeadingSpace = true
	// Rows are checked for at least 7 fields below; the 8th (display_active)
	// is optional, so rows need not all have the same number of fields.
	r.FieldsPerRecord = -1
	rows, err := r.ReadAll()
	if err != nil {
		return nil, fmt.Errorf("parse nvidia-smi csv: %w", err)
	}
	var out []Info
	for _, f := range rows {
		if len(f) < 7 {
			return nil, fmt.Errorf("nvidia-smi row has %d fields, want 7: %q", len(f), strings.Join(f, ","))
		}
		idx, err := strconv.Atoi(strings.TrimSpace(f[0]))
		if err != nil {
			return nil, fmt.Errorf("nvidia-smi index %q: %w", f[0], err)
		}
		total, err := atoiOrNA(f[2])
		if err != nil {
			return nil, fmt.Errorf("nvidia-smi memory.total %q: %w", f[2], err)
		}
		out = append(out, Info{
			Vendor: "nvidia", Index: idx, Name: strings.TrimSpace(f[1]),
			VRAMTotalMiB: total,
			VRAMFreeMiB:  mustOrNA(f[3]),
			UtilPercent:  percent(mustOrNA(f[4])),
			TempC:        float64(mustOrNA(f[5])),
			Driver:       strings.TrimSpace(f[6]),
			Display:      nvidiaDisplay(f),
		})
	}
	return out, nil
}

func atoiOrNA(s string) (int64, error) {
	s = strings.TrimSpace(s)
	if s == "" || strings.EqualFold(s, "[N/A]") || strings.EqualFold(s, "N/A") {
		return -1, nil
	}
	return strconv.ParseInt(s, 10, 64)
}

// percent narrows a parsed utilisation to int. Anything outside 0..100
// (including the -1 used for "not reported") is reported as -1, so a
// malformed tool output can never overflow the conversion.
func percent(v int64) int {
	if v < 0 || v > 100 {
		return -1
	}
	return int(v)
}

func mustOrNA(s string) int64 {
	v, err := atoiOrNA(s)
	if err != nil {
		return -1
	}
	return v
}

// nvidiaDisplay maps the optional display_active field to Info.Display.
func nvidiaDisplay(f []string) string {
	if len(f) < 8 {
		return ""
	}
	switch strings.ToLower(strings.TrimSpace(f[7])) {
	case "enabled":
		return DisplayOn
	case "disabled":
		return DisplayOff
	}
	return ""
}
