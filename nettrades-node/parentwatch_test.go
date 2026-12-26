package main

import (
	"context"
	"errors"
	"io"
	"strings"
	"sync"
	"testing"
	"time"
)

type logRec struct {
	mu    sync.Mutex
	lines []string
}

func (l *logRec) logf(f string, a ...any) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.lines = append(l.lines, f)
}

func waitDone(t *testing.T, ctx context.Context) {
	t.Helper()
	select {
	case <-ctx.Done():
	case <-time.After(2 * time.Second):
		t.Fatal("context was not cancelled")
	}
}

func TestExitWithParentOnEOF(t *testing.T) {
	r, w := io.Pipe()
	var l logRec
	ctx, cancel := exitWithParent(context.Background(), r, l.logf)
	defer cancel()
	if _, err := w.Write([]byte("ignored")); err != nil {
		t.Fatal(err)
	}
	select {
	case <-ctx.Done():
		t.Fatal("cancelled while the parent is still alive")
	case <-time.After(100 * time.Millisecond):
	}
	_ = w.Close() // the parent exits: the OS closes its end of the pipe
	waitDone(t, ctx)
	l.mu.Lock()
	defer l.mu.Unlock()
	if len(l.lines) != 1 || !strings.Contains(l.lines[0], "stdin closed") {
		t.Fatalf("log = %q", l.lines)
	}
}

func TestExitWithParentOnReadError(t *testing.T) {
	r, w := io.Pipe()
	var l logRec
	ctx, cancel := exitWithParent(context.Background(), r, l.logf)
	defer cancel()
	_ = w.CloseWithError(errors.New("broken pipe")) // Windows reports a dead parent this way
	waitDone(t, ctx)
	l.mu.Lock()
	defer l.mu.Unlock()
	if len(l.lines) != 1 || !strings.Contains(l.lines[0], "stdin: %v") {
		t.Fatalf("log = %q", l.lines)
	}
}

func TestExitWithParentFollowsParentContext(t *testing.T) {
	r, w := io.Pipe()
	defer w.Close()
	var l logRec
	parent, stop := context.WithCancel(context.Background())
	ctx, cancel := exitWithParent(parent, r, l.logf)
	defer cancel()
	stop() // e.g. SIGTERM
	waitDone(t, ctx)
}

func TestParseRunArgsExitWithParent(t *testing.T) {
	o, err := parseRunArgs(nil)
	if err != nil || o.ExitWithParent {
		t.Fatalf("default: %v %+v", err, o.ExitWithParent)
	}
	o, err = parseRunArgs([]string{"--exit-with-parent"})
	if err != nil || !o.ExitWithParent {
		t.Fatalf("--exit-with-parent: %v %+v", err, o.ExitWithParent)
	}
}
