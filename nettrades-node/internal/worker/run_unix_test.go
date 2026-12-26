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

// A fake rpc-server prints its arguments and the pin, then waits.
func TestStartRunsEachPlannedProcessWithItsPin(t *testing.T) {
	bin := filepath.Join(t.TempDir(), "rpc-server")
	script := "#!/bin/sh\necho \"args=$* pin=$CUDA_VISIBLE_DEVICES\"\nexec sleep 60\n"
	if err := os.WriteFile(bin, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	procs := []Proc{
		{Args: []string{"-H", "127.0.0.1", "-p", "50052"}, Env: []string{"CUDA_VISIBLE_DEVICES=0"}, Port: 50052, Device: "nvidia:0"},
		{Args: []string{"-H", "127.0.0.1", "-p", "50053"}, Env: []string{"CUDA_VISIBLE_DEVICES=1"}, Port: 50053, Device: "nvidia:1"},
	}
	var out syncBuf
	w, err := Start(context.Background(), bin, "127.0.0.1", procs, nil, &out, t.Logf)
	if err != nil {
		t.Fatal(err)
	}
	defer w.Stop()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) && !(strings.Contains(out.String(), "-p 50053 pin=1") && strings.Contains(out.String(), "-p 50052 pin=0")) {
		time.Sleep(20 * time.Millisecond)
	}
	if !strings.Contains(out.String(), "args=-H 127.0.0.1 -p 50052 pin=0") || !strings.Contains(out.String(), "args=-H 127.0.0.1 -p 50053 pin=1") {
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
