package hostsafety

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

var dgpu = gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", VRAMTotalMiB: 16000}}}

// A GPU never gets -ngl: an explicit layer count stops llama.cpp's --fit,
// which is what filled the GPU and froze desktops before.
func TestLlamaArgsNeverPinLayersOnGPU(t *testing.T) {
	for _, display := range []bool{true, false} {
		args := strings.Join(LlamaArgs(Host{GPUs: dgpu, Display: display, PhysicalCores: 8}), " ")
		if strings.Contains(args, "-ngl") || strings.Contains(args, "gpu-layers") {
			t.Errorf("display=%v: %q must not set the layer count", display, args)
		}
		if !strings.Contains(args, "--fit on") {
			t.Errorf("display=%v: %q must turn --fit on", display, args)
		}
	}
}

func TestReserveAndBatchFollowDisplay(t *testing.T) {
	disp := strings.Join(LlamaArgs(Host{GPUs: dgpu, Display: true, PhysicalCores: 8}), " ")
	if !strings.Contains(disp, "--fit-target 1536") || !strings.Contains(disp, "--ubatch-size 128") {
		t.Errorf("display GPU: %q", disp)
	}
	head := strings.Join(LlamaArgs(Host{GPUs: dgpu, Display: false, PhysicalCores: 8}), " ")
	if !strings.Contains(head, "--fit-target 512") || strings.Contains(head, "--ubatch-size") {
		t.Errorf("no display: %q", head)
	}
}

func TestCPULimitsAlwaysPresent(t *testing.T) {
	for _, h := range []Host{{GPUs: dgpu, Display: true, PhysicalCores: 8}, {PhysicalCores: 8}} {
		args := strings.Join(LlamaArgs(h), " ")
		for _, must := range []string{"--prio -1", "--poll 0", "--threads 6"} {
			if !strings.Contains(args, must) {
				t.Errorf("%q missing %q", args, must)
			}
		}
	}
	if args := strings.Join(LlamaArgs(Host{}), " "); !strings.HasPrefix(args, "-ngl 0 ") {
		t.Errorf("CPU only must keep every layer on the CPU: %q", args)
	}
}

func TestThreads(t *testing.T) {
	for _, c := range []struct{ phys, logical, want int }{
		{8, 16, 6}, {2, 4, 1}, {1, 1, 1}, {0, 16, 6}, {0, 2, 1}, {0, 0, 1}, {64, 128, 62},
	} {
		if got := Threads(c.phys, c.logical); got != c.want {
			t.Errorf("Threads(%d,%d)=%d want %d", c.phys, c.logical, got, c.want)
		}
	}
}

// DisplayDriven answers false only on positive evidence: a wrong "false"
// makes the reserve too small for the desktop.
func TestDisplayDriven(t *testing.T) {
	nvOff := []gpu.Info{{Vendor: "nvidia", Display: gpu.DisplayOff}}
	nvOn := []gpu.Info{{Vendor: "nvidia", Display: gpu.DisplayOn}}
	nvUnknown := []gpu.Info{{Vendor: "nvidia"}}
	amd := []gpu.Info{{Vendor: "amd"}}
	for _, c := range []struct {
		name  string
		goos  string
		wsl   bool
		gpus  []gpu.Info
		conns []string
		want  bool
	}{
		{"windows always", "windows", false, nvOff, nil, true},
		{"macOS always", "darwin", false, nil, nil, true},
		{"WSL: the GPU drives the Windows desktop", "linux", true, nvOff, nil, true},
		{"NVIDIA reports a display", "linux", false, nvOn, []string{"disconnected"}, true},
		{"a connector is connected", "linux", false, amd, []string{"disconnected", "connected"}, true},
		{"connectors read, none connected", "linux", false, amd, []string{"disconnected", "unknown"}, false},
		{"NVIDIA server without nvidia-drm", "linux", false, nvOff, nil, false},
		{"NVIDIA display state unknown", "linux", false, nvUnknown, nil, true},
		{"mixed vendors, no connectors", "linux", false, append(nvOff, amd...), nil, true},
		{"nothing known", "linux", false, nil, nil, true},
	} {
		if got := DisplayDriven(c.goos, c.wsl, c.gpus, c.conns); got != c.want {
			t.Errorf("%s: got %v want %v", c.name, got, c.want)
		}
	}
}

func TestConnectorStates(t *testing.T) {
	root := t.TempDir()
	for name, state := range map[string]string{"card0-HDMI-A-1": "disconnected\n", "card0-DP-1": "connected\n", "card1": "ignored"} {
		d := filepath.Join(root, name)
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(d, "status"), []byte(state), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	got := ConnectorStates(root)
	if len(got) != 2 || !(got[0] == "connected" || got[1] == "connected") {
		t.Errorf("got %q, want the two connector states", got)
	}
	if s := ConnectorStates(filepath.Join(root, "missing")); len(s) != 0 {
		t.Errorf("missing root must give no states, got %q", s)
	}
}

func TestIsWSL(t *testing.T) {
	if !IsWSL("6.18.58.1-microsoft-standard-WSL2\n") || !IsWSL("4.4.0-19041-Microsoft") {
		t.Error("WSL kernels not recognised")
	}
	if IsWSL("6.8.0-49-generic") {
		t.Error("a normal kernel taken for WSL")
	}
}

func TestMemoryCapBytes(t *testing.T) {
	const gib = uint64(1) << 30
	for _, c := range []struct{ total, want uint64 }{
		{0, 0},
		{64 * gib, 60 * gib},
		{16 * gib, 12 * gib},
		{8 * gib, 4 * gib},
		{6 * gib, 3 * gib},
		{4 * gib, 2 * gib},
	} {
		if got := MemoryCapBytes(c.total); got != c.want {
			t.Errorf("MemoryCapBytes(%d GiB)=%d want %d", c.total/gib, got, c.want)
		}
	}
}

func TestParseVMStat(t *testing.T) {
	out := []byte(`Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               10000.
Pages active:                            500000.
Pages inactive:                           20000.
Pages speculative:                         3000.
Pages throttled:                              0.
Pages wired down:                        200000.
Pages purgeable:                           1000.
`)
	if got, want := ParseVMStat(out), uint64(10000+20000+3000+1000)*16384; got != want {
		t.Fatalf("ParseVMStat = %d, want %d (free + inactive + speculative + purgeable)", got, want)
	}
	if ParseVMStat([]byte("Pages free: 10.\n")) != 0 {
		t.Error("no page size: 0 (unknown)")
	}
}

// A monitor that is switched off can look like one that isn't there, and the
// desktop keeps its memory. So one that was there stays there.
func TestAMonitorThatWasThereCounts(t *testing.T) {
	now := false
	m := &Monitor{Driven: func() bool { return now }}
	if m.Seen() {
		t.Error("a computer without a monitor has one")
	}
	now = true
	if !m.Seen() {
		t.Error("a monitor that is connected later isn't seen")
	}
	now = false
	if !m.Seen() {
		t.Error("a monitor that is switched off is forgotten")
	}
}
