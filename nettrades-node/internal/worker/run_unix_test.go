//go:build !windows

package worker

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

type syncBuf struct {
	mu sync.Mutex
	b  bytes.Buffer
}

func (s *syncBuf) Write(p []byte) (int, error) { s.mu.Lock(); defer s.mu.Unlock(); return s.b.Write(p) }
func (s *syncBuf) String() string              { s.mu.Lock(); defer s.mu.Unlock(); return s.b.String() }

// A fake rpc-server prints its arguments, then waits.
func TestStartRunsEachPlannedProcessForItsCard(t *testing.T) {
	bin := filepath.Join(t.TempDir(), "rpc-server")
	script := "#!/bin/sh\necho \"args=$* end\"\nexec sleep 60\n"
	if err := os.WriteFile(bin, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	procs := []Proc{
		{Args: []string{"-H", "127.0.0.1", "-p", "50052", "-d", "CUDA0"}, Port: 50052, Device: "CUDA0"},
		{Args: []string{"-H", "127.0.0.1", "-p", "50053", "-d", "CUDA1"}, Port: 50053, Device: "CUDA1"},
	}
	var out syncBuf
	w, err := Start(context.Background(), bin, "127.0.0.1", procs, nil, nil, &out, t.Logf)
	if err != nil {
		t.Fatal(err)
	}
	defer w.Stop()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) && !(strings.Contains(out.String(), "-p 50053 -d CUDA1 end") && strings.Contains(out.String(), "-p 50052 -d CUDA0 end")) {
		time.Sleep(20 * time.Millisecond)
	}
	if !strings.Contains(out.String(), "args=-H 127.0.0.1 -p 50052 -d CUDA0 end") || !strings.Contains(out.String(), "args=-H 127.0.0.1 -p 50053 -d CUDA1 end") {
		t.Fatalf("output = %q", out.String())
	}
	st := w.Status()
	if len(st) != 2 || st[0].State != "running" || st[0].PID == 0 {
		t.Fatalf("status = %+v", st)
	}
	if got := w.Backends(); len(got) != 2 || got[1] != "127.0.0.1:50053" {
		t.Fatalf("backends = %v", got)
	}
}

// The question opens no port, and its answer is a failure exit code.
func TestDevicesAsksRPCServer(t *testing.T) {
	dir := t.TempDir()
	write := func(name, body string) string {
		p := filepath.Join(dir, name)
		if err := os.WriteFile(p, []byte("#!/bin/sh\n"+body), 0o755); err != nil {
			t.Fatal(err)
		}
		return p
	}
	good := write("good", "[ \"$*\" = \"-d list\" ] || exit 9\necho 'available devices:' >&2\necho '  Vulkan0: A card (8 MiB, 8 MiB free)'\nexit 1\n")
	devs, err := Devices(context.Background(), good, nil)
	if err != nil || len(devs) != 1 || devs[0].ID != "Vulkan0" {
		t.Fatalf("devices = %+v, %v", devs, err)
	}
	broken := write("broken", "echo 'error while loading shared libraries: libx.so' >&2\nexit 127\n")
	if _, err := Devices(context.Background(), broken, nil); err == nil || !strings.Contains(err.Error(), "libx.so") {
		t.Fatalf("a program that doesn't start: %v", err)
	}
	if _, err := Devices(context.Background(), filepath.Join(dir, "missing"), nil); err == nil {
		t.Fatal("a missing program is an error")
	}
}

// rpc-server keeps parts (-c) only when all that is there was checked; else it
// starts all the same, without them.
func TestPartsAreKeptOnlyAfterTheCheck(t *testing.T) {
	bin := filepath.Join(t.TempDir(), "rpc-server")
	if err := os.WriteFile(bin, []byte("#!/bin/sh\necho \"args=$* end\"\nexec sleep 60\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	procs := []Proc{{Args: []string{"-p", "50052"}, Port: 50052, Device: "cpu"}}
	s := newShelf(t)
	s.write("00000000000000aa", "half a pa", 0)
	started := func(c *Cache, want string) {
		t.Helper()
		var out syncBuf
		w, err := Start(context.Background(), bin, "127.0.0.1", procs, nil, c, &out, t.Logf)
		if err != nil {
			t.Fatal(err)
		}
		defer w.Stop()
		for deadline := time.Now().Add(5 * time.Second); time.Now().Before(deadline) && !strings.Contains(out.String(), "end"); time.Sleep(10 * time.Millisecond) {
		}
		if !strings.Contains(out.String(), want) {
			t.Errorf("%q, want %q", out.String(), want)
		}
	}
	good := s.open(1000)
	started(good, "args=-p 50052 -c end")
	s.has()
	// The list of what is whole can't be written.
	bad := s.open(1000)
	bad.list = filepath.Join(s.mine, "gone", "list.json")
	s.put("a whole part", time.Hour)
	started(bad, "args=-p 50052 end")
}

// The daemon may be root. What isn't a file of rpc-server stays, and a link
// leads nowhere.
func TestOnlyPartsAreTouched(t *testing.T) {
	s := newShelf(t)
	other := filepath.Join(t.TempDir(), "00000000000000bb")
	if err := os.WriteFile(other, []byte("somebody's file"), 0o600); err != nil {
		t.Fatal(err)
	}
	s.write("notes.txt", "x", 2*Unused)
	if err := os.Symlink(other, filepath.Join(s.home, "rpc", "00000000000000bb")); err != nil {
		t.Fatal(err)
	}
	if err := s.open(1000).Settle(context.Background()); err != nil {
		t.Fatal(err)
	}
	s.has("notes.txt", "00000000000000bb")

	// The whole folder is a link to somewhere else.
	away := newShelf(t)
	if err := os.Remove(filepath.Join(away.home, "rpc")); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Dir(other), filepath.Join(away.home, "rpc")); err != nil {
		t.Fatal(err)
	}
	if _, err := OpenCache(away.home, away.mine, 1000, func(string) (int64, error) { return plenty, nil }, t.Logf); err == nil {
		t.Error("it followed the link")
	}
	if _, err := os.Stat(other); err != nil {
		t.Error("somebody's file is gone")
	}
}
