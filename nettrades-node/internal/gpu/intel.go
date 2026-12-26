package gpu

import (
	"context"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// IntelProvider reads Linux sysfs (/sys/class/drm/cardN/device). It finds
// Intel devices by PCI vendor id 0x8086. Discrete Arc cards expose
// mem_info_vram_* via the xe/i915 drivers on recent kernels; integrated GPUs
// share system RAM and are reported as Unified with VRAM -1 (unknown).
type IntelProvider struct{ root string }

func NewIntel(drmRoot string) *IntelProvider { return &IntelProvider{root: drmRoot} }

func (p *IntelProvider) Name() string { return "intel" }

func (p *IntelProvider) Query(ctx context.Context) ([]Info, error) {
	cards, _ := filepath.Glob(filepath.Join(p.root, "card[0-9]*"))
	var out []Info
	idx := 0
	for _, c := range cards {
		// card0-HDMI-A-1 etc. are connectors, not devices.
		if strings.Contains(filepath.Base(c), "-") {
			continue
		}
		dev := filepath.Join(c, "device")
		if strings.TrimSpace(readFile(filepath.Join(dev, "vendor"))) != "0x8086" {
			continue
		}
		in := Info{Vendor: "intel", Index: idx, VRAMTotalMiB: -1, VRAMFreeMiB: -1, UtilPercent: -1, TempC: -1}
		in.Name = intelName(dev)
		if total, ok := readInt(filepath.Join(dev, "mem_info_vram_total")); ok {
			in.VRAMTotalMiB = total / (1 << 20)
			if used, ok := readInt(filepath.Join(dev, "mem_info_vram_used")); ok {
				in.VRAMFreeMiB = (total - used) / (1 << 20)
			}
		} else {
			in.Unified = true // integrated: shares system memory
		}
		out = append(out, in)
		idx++
	}
	return out, nil
}

func intelName(dev string) string {
	// uevent has PCI_ID=8086:XXXX; there is no friendly name in sysfs.
	for _, l := range strings.Split(readFile(filepath.Join(dev, "uevent")), "\n") {
		if strings.HasPrefix(l, "PCI_ID=") {
			return "Intel GPU " + strings.TrimPrefix(l, "PCI_ID=")
		}
	}
	return "Intel GPU"
}

func readFile(p string) string {
	b, err := os.ReadFile(p)
	if err != nil {
		return ""
	}
	return string(b)
}

func readInt(p string) (int64, bool) {
	n, err := strconv.ParseInt(strings.TrimSpace(readFile(p)), 10, 64)
	return n, err == nil
}
