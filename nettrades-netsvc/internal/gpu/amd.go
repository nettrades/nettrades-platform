package gpu

import (
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

// AMDProvider reads rocm-smi (installed with ROCm).
type AMDProvider struct{ run Runner }

func NewAMD(r Runner) *AMDProvider { return &AMDProvider{run: r} }

func (p *AMDProvider) Name() string { return "amd" }

func (p *AMDProvider) Query(ctx context.Context) ([]Info, error) {
	if _, err := exec.LookPath("rocm-smi"); err != nil {
		if _, isExec := p.run.(ExecRunner); isExec {
			return nil, nil
		}
	}
	out, err := p.run.Run(ctx, "rocm-smi", "--showproductname", "--showmeminfo", "vram",
		"--showuse", "--showtemp", "--json")
	if err != nil {
		return nil, fmt.Errorf("rocm-smi: %w", err)
	}
	return ParseRocmSMI(out)
}

var cardRe = regexp.MustCompile(`^card(\d+)$`)

// ParseRocmSMI parses `rocm-smi ... --json`. The JSON is an object keyed by
// "card0", "card1", ... plus an optional "system" key which is ignored. Values
// are all strings. Key names differ slightly between ROCm releases, so each
// field is looked up by prefix rather than by exact key.
func ParseRocmSMI(b []byte) ([]Info, error) {
	var raw map[string]map[string]interface{}
	// "system" holds a different shape; decode loosely.
	var loose map[string]json.RawMessage
	if err := json.Unmarshal(b, &loose); err != nil {
		return nil, fmt.Errorf("parse rocm-smi json: %w", err)
	}
	raw = map[string]map[string]interface{}{}
	for k, v := range loose {
		if !cardRe.MatchString(k) {
			continue
		}
		m := map[string]interface{}{}
		if err := json.Unmarshal(v, &m); err != nil {
			return nil, fmt.Errorf("parse rocm-smi %s: %w", k, err)
		}
		raw[k] = m
	}
	keys := make([]string, 0, len(raw))
	for k := range raw {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool { return cardIndex(keys[i]) < cardIndex(keys[j]) })

	var out []Info
	for _, k := range keys {
		m := raw[k]
		name := str(find(m, "Card series", "Card Series", "Card model", "Card SKU"))
		total := toInt(find(m, "VRAM Total Memory (B)"))
		used := toInt(find(m, "VRAM Total Used Memory (B)"))
		in := Info{
			Vendor: "amd", Index: cardIndex(k), Name: name,
			VRAMTotalMiB: -1, VRAMFreeMiB: -1, UtilPercent: -1, TempC: -1,
		}
		if total >= 0 {
			in.VRAMTotalMiB = total / (1 << 20)
			if used >= 0 {
				in.VRAMFreeMiB = (total - used) / (1 << 20)
			}
		}
		if u := toInt(find(m, "GPU use (%)")); u >= 0 {
			in.UtilPercent = int(u)
		}
		if t, err := strconv.ParseFloat(str(find(m, "Temperature (Sensor edge) (C)", "Temperature (Sensor junction) (C)")), 64); err == nil {
			in.TempC = t
		}
		out = append(out, in)
	}
	return out, nil
}

func cardIndex(k string) int {
	m := cardRe.FindStringSubmatch(k)
	if m == nil {
		return -1
	}
	n, _ := strconv.Atoi(m[1])
	return n
}

// find returns the value of the first key that matches any candidate exactly.
func find(m map[string]interface{}, cands ...string) interface{} {
	for _, c := range cands {
		if v, ok := m[c]; ok {
			return v
		}
	}
	return nil
}

func str(v interface{}) string {
	switch t := v.(type) {
	case string:
		return strings.TrimSpace(t)
	case float64:
		return strconv.FormatFloat(t, 'f', -1, 64)
	}
	return ""
}

func toInt(v interface{}) int64 {
	n, err := strconv.ParseInt(str(v), 10, 64)
	if err != nil {
		return -1
	}
	return n
}
