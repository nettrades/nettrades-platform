package hostsafety

import (
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

func TestPhysicalCoresFromSysfs(t *testing.T) {
	root := t.TempDir()
	// Two packages; package 0 has core 0 with two threads (cpu0, cpu1) and
	// core 1 (cpu2); package 1 has core 0 (cpu3): 3 physical cores.
	for cpu, pc := range map[string][2]string{"cpu0": {"0", "0"}, "cpu1": {"0", "0"}, "cpu2": {"0", "1"}, "cpu3": {"1", "0"}} {
		d := filepath.Join(root, cpu, "topology")
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
		os.WriteFile(filepath.Join(d, "physical_package_id"), []byte(pc[0]+"\n"), 0o644)
		os.WriteFile(filepath.Join(d, "core_id"), []byte(pc[1]+"\n"), 0o644)
	}
	os.MkdirAll(filepath.Join(root, "cpufreq"), 0o755) // not a CPU directory
	if got := physicalCoresFrom(root); got != 3 {
		t.Errorf("got %d want 3", got)
	}
	if got := physicalCoresFrom(filepath.Join(root, "none")); got != 0 {
		t.Errorf("missing sysfs: got %d want 0", got)
	}
}

func TestMemTotal(t *testing.T) {
	if got := memTotalFrom([]byte("MemTotal:       16303400 kB\nMemFree: 1 kB\n")); got != 16303400*1024 {
		t.Errorf("got %d", got)
	}
	if got := memTotalFrom([]byte("MemFree: 1 kB\n")); got != 0 {
		t.Errorf("no MemTotal: got %d", got)
	}
}

// The engine process is marked to be stopped first when memory runs out.
func TestApplyToEngineSetsOOMScore(t *testing.T) {
	cmd := exec.Command("sleep", "30")
	if err := cmd.Start(); err != nil {
		t.Skip("cannot start a child process here:", err)
	}
	defer cmd.Process.Kill()
	if err := ApplyToEngine(cmd.Process.Pid, 0); err != nil {
		t.Fatal(err)
	}
	b, err := os.ReadFile("/proc/" + strconv.Itoa(cmd.Process.Pid) + "/oom_score_adj")
	if err != nil {
		t.Fatal(err)
	}
	if strings.TrimSpace(string(b)) != strconv.Itoa(EngineOOMScoreAdj) {
		t.Errorf("oom_score_adj = %q want %d", strings.TrimSpace(string(b)), EngineOOMScoreAdj)
	}
}

func TestMemAvailableFromMeminfo(t *testing.T) {
	m := []byte("MemTotal:       32000000 kB\nMemFree:         1000000 kB\nMemAvailable:   12000000 kB\nSwapFree:       8000000 kB\n")
	if got := memAvailableFrom(m); got != 12000000*1024 {
		t.Fatalf("MemAvailable = %d", got)
	}
	if memAvailableFrom([]byte("MemTotal: 1 kB\n")) != 0 {
		t.Error("no MemAvailable line: 0 (unknown)")
	}
}
