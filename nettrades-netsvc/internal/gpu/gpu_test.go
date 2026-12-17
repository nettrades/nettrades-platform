package gpu

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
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

func TestUtilPercentOutOfRangeIsUnknown(t *testing.T) {
	got, err := ParseNvidiaSMI([]byte("0, A, 100, 50, 9223372036854775807, 40, 1\n1, B, 100, 50, 101, 40, 1\n2, C, 100, 50, 100, 40, 1\n"))
	if err != nil {
		t.Fatal(err)
	}
	if got[0].UtilPercent != -1 || got[1].UtilPercent != -1 || got[2].UtilPercent != 100 {
		t.Errorf("nvidia: want -1, -1, 100, got %d, %d, %d", got[0].UtilPercent, got[1].UtilPercent, got[2].UtilPercent)
	}
	amd, err := ParseRocmSMI([]byte(`{"card0": {"Card Series": "X", "GPU use (%)": "4294967296"}}`))
	if err != nil {
		t.Fatal(err)
	}
	if amd[0].UtilPercent != -1 {
		t.Errorf("amd: want -1 for an out-of-range value, got %d", amd[0].UtilPercent)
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

type slowProvider struct{ d time.Duration }

func (slowProvider) Name() string { return "slow" }
func (s slowProvider) Query(ctx context.Context) ([]Info, error) {
	select {
	case <-time.After(s.d):
		return []Info{{Vendor: "amd"}}, nil
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

type countProvider struct{ n *int }

func (countProvider) Name() string { return "count" }
func (c countProvider) Query(context.Context) ([]Info, error) {
	*c.n++
	return []Info{{Vendor: "nvidia", VRAMTotalMiB: 8000}}, nil
}

func TestDetectIsBoundedByContext(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	start := time.Now()
	r := fakeRunner{"nvidia-smi": {out: []byte("0, RTX, 8192, 8000, 1, 30, 1.0\n")}}
	res := Detect(ctx, []Provider{slowProvider{time.Minute}, NewNvidia(r)})
	if time.Since(start) > 2*time.Second {
		t.Fatal("Detect waited for a hung provider")
	}
	if len(res.GPUs) != 1 || res.Errors["slow"] == "" {
		t.Errorf("fast result kept, slow one reported: %+v", res)
	}
}

func TestCacheReusesWithinTTL(t *testing.T) {
	n := 0
	now := time.Unix(1000, 0)
	c := &Cache{Providers: []Provider{countProvider{&n}}, TTL: 5 * time.Second, Timeout: time.Second, Now: func() time.Time { return now }}
	c.Get(context.Background())
	c.Get(context.Background())
	if n != 1 {
		t.Errorf("want 1 detect within TTL, got %d", n)
	}
	now = now.Add(6 * time.Second)
	c.Get(context.Background())
	if n != 2 {
		t.Errorf("want re-detect after TTL, got %d", n)
	}
}

func TestHasOffloadGPU(t *testing.T) {
	cases := []struct {
		gpus []Info
		want bool
	}{
		{nil, false},
		{[]Info{{Vendor: "intel", Unified: true, VRAMTotalMiB: -1}}, false},
		{[]Info{{Vendor: "nvidia", VRAMTotalMiB: 8192}}, true},
		{[]Info{{Vendor: "amd", VRAMTotalMiB: -1}}, false},
		{[]Info{{Vendor: "apple", Unified: true, VRAMTotalMiB: 65536}}, true},
	}
	for i, c := range cases {
		if got := (Result{GPUs: c.gpus}).HasOffloadGPU(); got != c.want {
			t.Errorf("case %d: got %v want %v", i, got, c.want)
		}
	}
}

// display_active (host safety, issue #171) is the optional eighth field.
func TestParseNvidiaSMIDisplayActive(t *testing.T) {
	got, err := ParseNvidiaSMI([]byte("0, A, 100, 50, 1, 40, 1, Enabled\n1, B, 100, 50, 1, 40, 1, Disabled\n2, C, 100, 50, 1, 40, 1, [N/A]\n3, D, 100, 50, 1, 40, 1\n"))
	if err != nil {
		t.Fatal(err)
	}
	want := []string{DisplayOn, DisplayOff, "", ""}
	for i, g := range got {
		if g.Display != want[i] {
			t.Errorf("row %d: Display=%q want %q", i, g.Display, want[i])
		}
	}
}
