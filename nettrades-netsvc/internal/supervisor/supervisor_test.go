package supervisor

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/proctest"
)

// TestHelperProcess is the child. The tests re-exec the test binary into it,
// which is how os/exec itself is tested: no external program is needed.
func TestHelperProcess(t *testing.T) {
	mode := os.Getenv("NT_HELPER")
	if mode == "" {
		return
	}
	switch mode {
	case "serve": // run until asked to stop, then exit 0 (a clean llama-server)
		c := make(chan os.Signal, 1)
		signal.Notify(c, syscall.SIGTERM, os.Interrupt)
		<-c
		os.Exit(0)
	case "ignore": // ignores SIGTERM: must be killed after StopTimeout
		signal.Ignore(syscall.SIGTERM, os.Interrupt)
		time.Sleep(time.Minute)
		os.Exit(0)
	case "marker": // write NT_MARKER_VALUE to NT_MARKER, then serve
		os.WriteFile(os.Getenv("NT_MARKER"), []byte(os.Getenv("NT_MARKER_VALUE")), 0o644)
		c := make(chan os.Signal, 1)
		signal.Notify(c, syscall.SIGTERM, os.Interrupt)
		<-c
		os.Exit(0)
	case "crash":
		os.Exit(3)
	case "crash-once": // crash the first time, serve afterwards
		marker := os.Getenv("NT_MARKER")
		if _, err := os.Stat(marker); err != nil {
			os.WriteFile(marker, []byte("x"), 0o644)
			os.Exit(2)
		}
		c := make(chan os.Signal, 1)
		signal.Notify(c, syscall.SIGTERM, os.Interrupt)
		<-c
		os.Exit(0)
	}
	os.Exit(0)
}

func cfg(t *testing.T, mode string, extra ...string) Config {
	env := append(os.Environ(), "NT_HELPER="+mode)
	env = append(env, extra...)
	return Config{
		Path: os.Args[0], Args: []string{"-test.run=TestHelperProcess"}, Env: env,
		StopTimeout: 500 * time.Millisecond, MinBackoff: 10 * time.Millisecond,
		MaxBackoff: 40 * time.Millisecond, StableAfter: time.Hour, MaxCrashes: 4,
		Logf: t.Logf,
	}
}

func waitFor(t *testing.T, what string, cond func() bool) {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		if cond() {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("timed out waiting for %s", what)
}

// pidAlive is a real check on every OS (internal/proctest).
func pidAlive(pid int) bool { return proctest.Alive(pid) }

func TestStartAndGracefulStop(t *testing.T) {
	s := New(cfg(t, "serve"))
	if err := s.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	st := s.Status()
	if st.State != StateRunning || st.PID == 0 {
		t.Fatalf("want running with a pid, got %+v", st)
	}
	if err := s.Start(context.Background()); err != ErrAlreadyRunning {
		t.Errorf("second Start must be ErrAlreadyRunning, got %v", err)
	}
	pid := st.PID
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := s.Stop(ctx); err != nil {
		t.Fatal(err)
	}
	if got := s.Status(); got.State != StateStopped || got.PID != 0 {
		t.Errorf("after Stop want stopped/no pid, got %+v", got)
	}
	if pidAlive(pid) {
		t.Errorf("child %d still alive after Stop (orphan)", pid)
	}
}

func TestStartFailsForMissingBinary(t *testing.T) {
	c := cfg(t, "serve")
	c.Path = filepath.Join(t.TempDir(), "does-not-exist")
	s := New(c)
	if err := s.Start(context.Background()); err == nil {
		t.Fatal("expected an error for a missing binary")
	}
	if s.Status().State != StateStopped {
		t.Errorf("state must be stopped, got %+v", s.Status())
	}
}

func TestRestartsAfterCrash(t *testing.T) {
	marker := filepath.Join(t.TempDir(), "m")
	s := New(cfg(t, "crash-once", "NT_MARKER="+marker))
	if err := s.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	defer s.Stop(context.Background())
	waitFor(t, "restart after crash", func() bool {
		st := s.Status()
		return st.Restarts >= 1 && st.State == StateRunning && st.PID != 0
	})
	if s.Status().LastExit == "" {
		t.Error("LastExit should record why the child died")
	}
}

func TestGivesUpAfterMaxCrashes(t *testing.T) {
	s := New(cfg(t, "crash"))
	if err := s.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	waitFor(t, "failed state", func() bool { return s.Status().State == StateFailed })
	s.Wait() // the loop must have exited, not be spinning
	if s.Status().Restarts < 1 {
		t.Errorf("expected at least one restart before giving up: %+v", s.Status())
	}
}

func TestStopKillsChildThatIgnoresSIGTERM(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("windows always kills; nothing to escalate") // platform fact, not a weakened check
	}
	s := New(cfg(t, "ignore"))
	if err := s.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	pid := s.Status().PID
	time.Sleep(150 * time.Millisecond) // let the helper install its handler
	start := time.Now()
	if err := s.Stop(context.Background()); err != nil {
		t.Fatal(err)
	}
	if d := time.Since(start); d < 400*time.Millisecond || d > 5*time.Second {
		t.Errorf("expected stop to wait ~StopTimeout (500ms) before killing, took %s", d)
	}
	if pidAlive(pid) {
		t.Error("child survived Stop")
	}
}

func TestContextCancelStopsChild(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	s := New(cfg(t, "serve"))
	if err := s.Start(ctx); err != nil {
		t.Fatal(err)
	}
	cancel()
	waitFor(t, "stop on ctx cancel", func() bool { return s.Status().State == StateStopped })
}

func TestSwapReplacesArgs(t *testing.T) {
	s := New(cfg(t, "serve"))
	if err := s.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	defer s.Stop(context.Background())
	old := s.Status().PID
	if err := s.Swap(context.Background(), []string{"-test.run=TestHelperProcess", "-test.v"}); err != nil {
		t.Fatal(err)
	}
	st := s.Status()
	if st.State != StateRunning || st.PID == old {
		t.Errorf("swap must give a new running process: old=%d now=%+v", old, st)
	}
}

// OnStart runs for the first start and for every restart after a crash, so
// the host safety limits reach each new engine process (issue #171).
func TestOnStartRunsForEveryStart(t *testing.T) {
	marker := filepath.Join(t.TempDir(), "crashed")
	c := cfg(t, "crash-once", "NT_MARKER="+marker)
	var mu sync.Mutex
	var pids []int
	c.OnStart = func(pid int) error {
		mu.Lock()
		defer mu.Unlock()
		pids = append(pids, pid)
		return errors.New("hook errors are logged, not fatal")
	}
	s := New(c)
	if err := s.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	defer s.Stop(context.Background())
	waitFor(t, "a restart after the crash", func() bool {
		mu.Lock()
		defer mu.Unlock()
		return len(pids) >= 2
	})
	mu.Lock()
	defer mu.Unlock()
	if pids[0] == pids[1] || pids[1] != s.Status().PID {
		t.Errorf("hook pids %v, running pid %d", pids, s.Status().PID)
	}
}

// Prepare runs on every start, after the supervisor's own setup, so the
// worker role can make rpc-server run under its own account.
func TestPrepareChangesEveryStart(t *testing.T) {
	marker := filepath.Join(t.TempDir(), "m")
	c := cfg(t, "marker", "NT_MARKER="+marker)
	calls := 0
	c.Prepare = func(cmd *exec.Cmd) {
		calls++
		cmd.Env = append(cmd.Env, "NT_MARKER_VALUE=prepared")
	}
	s := New(c)
	if err := s.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	defer func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = s.Stop(ctx)
	}()
	waitFor(t, "the child to write the marker", func() bool {
		b, err := os.ReadFile(marker)
		return err == nil && string(b) == "prepared"
	})
	if calls != 1 {
		t.Fatalf("Prepare called %d times, want 1", calls)
	}
}
