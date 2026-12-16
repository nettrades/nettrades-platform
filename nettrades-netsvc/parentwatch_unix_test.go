//go:build !windows

package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

// A crashed Launcher closes all three of the daemon's pipes at once. The
// daemon then logs "parent process gone" to the closed stderr; that write must
// not kill it, or llama-server is never stopped. The helper below is this test
// binary run again as a child: it waits for stdin to close exactly like
// runCmd, writes to its closed stderr, then records that it reached the
// shutdown step. It hooks in from init so daemon_test.go's TestMain stays
// the only one.
func init() {
	if out := os.Getenv("NETSVC_PIPE_HELPER"); out != "" {
		if os.Getenv("NETSVC_PIPE_HELPER_SURVIVE") == "1" {
			survivePipeClose()
		}
		ctx, cancel := exitWithParent(context.Background(), os.Stdin, func(f string, a ...any) {
			fmt.Fprintf(os.Stderr, f+"\n", a...)
		})
		defer cancel()
		<-ctx.Done()
		for i := 0; i < 3; i++ {
			fmt.Fprintln(os.Stderr, "nettrades-node stopped") // like the shutdown logs
			time.Sleep(10 * time.Millisecond)
		}
		_ = os.WriteFile(out, []byte("reached shutdown"), 0o600)
		os.Exit(0)
	}
}

func runPipeHelper(t *testing.T, survive bool) (marker bool, err error) {
	t.Helper()
	out := filepath.Join(t.TempDir(), "marker")
	cmd := exec.Command(os.Args[0], "-test.run=^$")
	cmd.Env = append(os.Environ(), "NETSVC_PIPE_HELPER="+out)
	if survive {
		cmd.Env = append(cmd.Env, "NETSVC_PIPE_HELPER_SURVIVE=1")
	}
	stdin, _ := cmd.StdinPipe()
	stdout, _ := cmd.StdoutPipe()
	stderr, _ := cmd.StderrPipe()
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	time.Sleep(200 * time.Millisecond) // let it start reading stdin
	// The parent dies: every pipe end it held closes together.
	_ = stdout.Close()
	_ = stderr.Close()
	_ = stdin.Close()
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	select {
	case err = <-done:
	case <-time.After(10 * time.Second):
		_ = cmd.Process.Kill()
		t.Fatal("helper did not exit after its pipes closed")
	}
	_, statErr := os.Stat(out)
	return statErr == nil, err
}

func TestExitWithParentSurvivesClosedStdio(t *testing.T) {
	marker, err := runPipeHelper(t, true)
	if err != nil {
		t.Fatalf("helper exited with %v; want a clean exit after its pipes closed", err)
	}
	if !marker {
		t.Fatal("helper never reached the shutdown step")
	}
}

// Control: without survivePipeClose the same sequence is killed by SIGPIPE.
// This is the bug the fix is for; if this ever passes cleanly the test above
// is no longer proving anything.
func TestClosedStdioKillsWithoutFix(t *testing.T) {
	marker, err := runPipeHelper(t, false)
	var ee *exec.ExitError
	if !errors.As(err, &ee) {
		t.Fatalf("helper exited with %v; want death by SIGPIPE", err)
	}
	ws, ok := ee.Sys().(syscall.WaitStatus)
	if !ok || !ws.Signaled() || ws.Signal() != syscall.SIGPIPE {
		t.Fatalf("helper exit status %v; want killed by SIGPIPE", ee)
	}
	if marker {
		t.Fatal("helper reached shutdown despite SIGPIPE")
	}
}
