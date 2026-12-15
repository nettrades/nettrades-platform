package gpu

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

type fakeRunner map[string]struct {
	out []byte
	err error
}

func (f fakeRunner) Run(_ context.Context, name string, args ...string) ([]byte, error) {
	r, ok := f[name]
	if !ok {
		return nil, errors.New("not found: " + name)
	}
	return r.out, r.err
}

func TestParseNvidiaSMI(t *testing.T) {
	in := []byte("0, NVIDIA GeForce RTX 5070 Ti, 16303, 15012, 3, 41, 576.80\n" +
		"1, NVIDIA GeForce RTX 3060, 12288, [N/A], [N/A], 55, 576.80\n")
	got, err := ParseNvidiaSMI(in)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 {
		t.Fatalf("want 2 gpus, got %d", len(got))
	}
	if got[0].Name != "NVIDIA GeForce RTX 5070 Ti" || got[0].VRAMTotalMiB != 16303 ||
		got[0].VRAMFreeMiB != 15012 || got[0].UtilPercent != 3 || got[0].TempC != 41 || got[0].Driver != "576.80" {
		t.Errorf("gpu0 wrong: %+v", got[0])
	}
	if got[1].VRAMFreeMiB != -1 || got[1].UtilPercent != -1 {
		t.Errorf("[N/A] must become -1: %+v", got[1])
	}
}

func TestParseNvidiaSMIRejectsGarbage(t *testing.T) {
	if _, err := ParseNvidiaSMI([]byte("0, only, three")); err == nil {
		t.Error("short row must be an error")
	}
	if _, err := ParseNvidiaSMI([]byte("x, n, 1, 1, 1, 1, d")); err == nil {
		t.Error("non-numeric index must be an error")
	}
	if got, err := ParseNvidiaSMI([]byte("  \n")); err != nil || got != nil {
		t.Errorf("empty output is no GPUs, got %v %v", got, err)
	}
}

func TestParseRocmSMI(t *testing.T) {
	in := []byte(`{
	  "card1": {"Card Series": "Radeon RX 7900 XTX", "VRAM Total Memory (B)": "25753026560",
	            "VRAM Total Used Memory (B)": "1073741824", "GPU use (%)": "7",
	            "Temperature (Sensor edge) (C)": "39.0"},
	  "card0": {"Card Series": "Radeon RX 6600", "VRAM Total Memory (B)": "8573157376"},
	  "system": {"Driver version": "6.8.5"}
	}`)
	got, err := ParseRocmSMI(in)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 || got[0].Index != 0 || got[1].Index != 1 {
		t.Fatalf("cards must be sorted by index and system ignored: %+v", got)
	}
	if got[1].VRAMTotalMiB != 24560 || got[1].VRAMFreeMiB != 23536 || got[1].UtilPercent != 7 || got[1].TempC != 39 {
		t.Errorf("card1 wrong: %+v", got[1])
	}
	if got[0].VRAMFreeMiB != -1 || got[0].UtilPercent != -1 {
		t.Errorf("missing fields must be -1: %+v", got[0])
	}
	if _, err := ParseRocmSMI([]byte("not json")); err == nil {
		t.Error("bad json must be an error")
	}
}

func TestIntelSysfs(t *testing.T) {
	root := t.TempDir()
	mk := func(card, vendor string, files map[string]string) {
		d := filepath.Join(root, card, "device")
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
		os.WriteFile(filepath.Join(d, "vendor"), []byte(vendor+"\n"), 0o644)
		os.WriteFile(filepath.Join(d, "uevent"), []byte("PCI_ID=8086:56A0\n"), 0o644)
		for k, v := range files {
			os.WriteFile(filepath.Join(d, k), []byte(v), 0o644)
		}
	}
	mk("card0", "0x10de", nil) // NVIDIA: must be skipped
	mk("card1", "0x8086", map[string]string{"mem_info_vram_total": "17179869184\n", "mem_info_vram_used": "1073741824\n"})
	mk("card2", "0x8086", nil) // integrated
	os.MkdirAll(filepath.Join(root, "card1-HDMI-A-1"), 0o755)

	got, err := NewIntel(root).Query(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 {
		t.Fatalf("want 2 intel gpus, got %+v", got)
	}
	if got[0].VRAMTotalMiB != 16384 || got[0].VRAMFreeMiB != 15360 || got[0].Unified {
		t.Errorf("discrete wrong: %+v", got[0])
	}
	if !got[1].Unified || got[1].VRAMTotalMiB != -1 {
		t.Errorf("integrated must be unified/unknown: %+v", got[1])
	}
}

func TestParseSystemProfiler(t *testing.T) {
	sp := []byte(`{"SPDisplaysDataType":[{"sppci_model":"Apple M3 Max","sppci_cores":"40"},{"sppci_model":"AMD Radeon Pro 5500M"}]}`)
	got, err := ParseSystemProfiler(sp, []byte("68719476736\n"))
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0].Name != "Apple M3 Max" || got[0].VRAMTotalMiB != 65536 || !got[0].Unified {
		t.Errorf("apple wrong: %+v", got)
	}
}

func TestDetectMergesAndRecordsErrors(t *testing.T) {
	r := fakeRunner{
		"nvidia-smi": {out: []byte("0, RTX, 8192, 8000, 1, 30, 1.0\n")},
		"rocm-smi":   {err: errors.New("boom")},
	}
	res := Detect(context.Background(), []Provider{NewAMD(r), NewNvidia(r)})
	if len(res.GPUs) != 1 || res.GPUs[0].Vendor != "nvidia" {
		t.Errorf("want one nvidia gpu: %+v", res.GPUs)
	}
	if res.Errors["amd"] == "" {
		t.Errorf("a failing provider must be reported, not hidden: %+v", res.Errors)
	}
}
