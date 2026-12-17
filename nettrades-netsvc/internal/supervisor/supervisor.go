// =============================================================================
// FILE: nettrades-netsvc/internal/supervisor/supervisor.go
// PURPOSE:
//   Supervises ONE child process (llama-server) for the Node daemon.
//   (issue #70, ADR-030: "Process supervision of llama-server (os/exec,
//   context cancellation)".)
//
//   Guarantees:
//     - start:    Start() returns once the child has been spawned, or an error
//                 if it could not be.
//     - crash:    if the child exits while we did not ask it to, it is
//                 restarted with exponential backoff. A run that lasted at
//                 least StableAfter resets the backoff and the crash counter.
//                 MaxCrashes consecutive short-lived runs put the supervisor
//                 in StateFailed instead of restarting forever.
//     - stop:     Stop() asks the child to terminate (SIGTERM on Unix; Windows
//                 has no console signal for a detached child, so it is
//                 killed), waits StopTimeout, then kills it. Stop only returns
//                 after the child has been reaped, so no orphan is left.
//     - swap:     Swap() replaces the argument list (used to load a different
//                 model) with a graceful stop followed by a fresh start.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package supervisor

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os/exec"
	"sync"
	"time"
)

type State string

const (
	StateStopped  State = "stopped"
	StateRunning  State = "running"
	StateBackoff  State = "backoff"
	StateFailed   State = "failed"
	StateStopping State = "stopping"
)

// Config describes the child. Args is an array; it is never joined into a
// shell string.
type Config struct {
	Path        string
	Args        []string
	Env         []string // nil = inherit
	Dir         string   // working directory; "" = inherit
	Stdout      io.Writer
	Stderr      io.Writer
	StopTimeout time.Duration // default 10s
	MinBackoff  time.Duration // default 500ms
	MaxBackoff  time.Duration // default 15s
	StableAfter time.Duration // default 30s
	MaxCrashes  int           // default 5
	Logf        func(format string, a ...any)
	// OnExit, if set, is called after every child exit; unexpected is
	// false when the exit was caused by Stop/Swap/context cancellation.
	OnExit func(err error, unexpected bool)
	// OnStart, if set, is called with the process ID after every start,
	// including restarts after a crash. The engine uses it to apply the host
	// safety limits (memory cap, OOM score) to each new llama-server process.
	// An error is logged; the child keeps running.
	OnStart func(pid int) error
	// Prepare, if set, is called on the command before every start, after
	// the supervisor's own setup. The GPU worker role uses it to run
	// rpc-server under its own account (internal/worker).
	Prepare func(cmd *exec.Cmd)
}

func (c *Config) defaults() {
	if c.StopTimeout == 0 {
		c.StopTimeout = 10 * time.Second
	}
	if c.MinBackoff == 0 {
		c.MinBackoff = 500 * time.Millisecond
	}
	if c.MaxBackoff == 0 {
		c.MaxBackoff = 15 * time.Second
	}
	if c.StableAfter == 0 {
		c.StableAfter = 30 * time.Second
	}
	if c.MaxCrashes == 0 {
		c.MaxCrashes = 5
	}
	if c.Logf == nil {
		c.Logf = func(string, ...any) {}
	}
}

// Status is a snapshot for the API.
type Status struct {
	State    State  `json:"state"`
	PID      int    `json:"pid"`
	Restarts int    `json:"restarts"`
	LastExit string `json:"last_exit,omitempty"`
}

var ErrAlreadyRunning = errors.New("supervisor: already running")

type Supervisor struct {
	mu     sync.Mutex
	cfg    Config
	state  State
	pid    int
	rest   int
	last   string
	cancel context.CancelFunc
	done   chan struct{} // closed when the run loop has fully exited
}

func New(cfg Config) *Supervisor {
	cfg.defaults()
	return &Supervisor{cfg: cfg, state: StateStopped}
}

func (s *Supervisor) Status() Status {
	s.mu.Lock()
	defer s.mu.Unlock()
	return Status{State: s.state, PID: s.pid, Restarts: s.rest, LastExit: s.last}
}

// Start spawns the child and begins supervising it. ctx bounds the lifetime
// of the supervisor: cancelling it is equivalent to Stop().
func (s *Supervisor) Start(ctx context.Context) error {
	s.mu.Lock()
	if s.done != nil {
		select {
		case <-s.done:
		default:
			s.mu.Unlock()
			return ErrAlreadyRunning
		}
	}
	runCtx, cancel := context.WithCancel(ctx)
	s.cancel = cancel
	done := make(chan struct{})
	s.done = done
	s.rest = 0
	cfg := s.cfg
	s.mu.Unlock()

	first, err := s.spawn(runCtx, cfg)
	if err != nil {
		cancel()
		close(done)
		s.setState(StateStopped, 0)
		return fmt.Errorf("start %s: %w", cfg.Path, err)
	}
	go s.loop(runCtx, cfg, first, done)
	return nil
}

// Stop gracefully stops the child and waits until it has been reaped.
func (s *Supervisor) Stop(ctx context.Context) error {
	s.mu.Lock()
	cancel, done := s.cancel, s.done
	if done == nil {
		s.mu.Unlock()
		return nil
	}
	if s.state != StateStopped && s.state != StateFailed {
		s.state = StateStopping
	}
	s.mu.Unlock()
	cancel()
	select {
	case <-done:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

// Swap replaces the argument list and restarts the child with it. A failed
// start leaves the supervisor stopped; the error says why.
func (s *Supervisor) Swap(ctx context.Context, args []string) error {
	if err := s.Stop(ctx); err != nil {
		return err
	}
	s.mu.Lock()
	s.cfg.Args = append([]string(nil), args...)
	s.mu.Unlock()
	return s.Start(ctx)
}

// Wait blocks until the run loop has exited (after Stop, or StateFailed).
func (s *Supervisor) Wait() {
	s.mu.Lock()
	d := s.done
	s.mu.Unlock()
	if d != nil {
		<-d
	}
}

func (s *Supervisor) setState(st State, pid int) {
	s.mu.Lock()
	s.state, s.pid = st, pid
	s.mu.Unlock()
}

// running is one child incarnation. wait blocks until it has exited and been
// reaped. A failed spawn is represented as an incarnation that is already dead.
type running struct {
	wait func() error
	at   time.Time
}

func (s *Supervisor) spawn(ctx context.Context, cfg Config) (*running, error) {
	cmd := exec.CommandContext(ctx, cfg.Path, cfg.Args...)
	cmd.Env = cfg.Env
	cmd.Dir = cfg.Dir
	cmd.Stdout, cmd.Stderr = cfg.Stdout, cfg.Stderr
	// Graceful first: ctx cancellation sends the terminate signal, and
	// WaitDelay turns into a hard kill if the child ignores it.
	cmd.Cancel = func() error { return terminate(cmd.Process) }
	cmd.WaitDelay = cfg.StopTimeout
	configureChild(cmd)
	if cfg.Prepare != nil {
		cfg.Prepare(cmd)
	}
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	s.setState(StateRunning, cmd.Process.Pid)
	cfg.Logf("supervisor: started %s pid=%d", cfg.Path, cmd.Process.Pid)
	if cfg.OnStart != nil {
		if err := cfg.OnStart(cmd.Process.Pid); err != nil {
			cfg.Logf("supervisor: start hook for pid=%d: %v", cmd.Process.Pid, err)
		}
	}
	return &running{wait: cmd.Wait, at: time.Now()}, nil
}

func (s *Supervisor) loop(ctx context.Context, cfg Config, cur *running, done chan struct{}) {
	defer close(done)
	backoff := cfg.MinBackoff
	crashes := 0
	for {
		err := cur.wait()
		ranFor := time.Since(cur.at)
		s.mu.Lock()
		s.last = exitText(err)
		s.pid = 0
		s.mu.Unlock()

		if cfg.OnExit != nil {
			cfg.OnExit(err, ctx.Err() == nil)
		}
		if ctx.Err() != nil {
			s.setState(StateStopped, 0)
			cfg.Logf("supervisor: stopped (%s)", exitText(err))
			return
		}
		if ranFor >= cfg.StableAfter {
			backoff, crashes = cfg.MinBackoff, 0
		}
		crashes++
		if crashes >= cfg.MaxCrashes {
			s.setState(StateFailed, 0)
			cfg.Logf("supervisor: giving up after %d consecutive crashes (last: %s)", crashes, exitText(err))
			return
		}
		cfg.Logf("supervisor: child exited (%s); restarting in %s", exitText(err), backoff)
		s.setState(StateBackoff, 0)
		select {
		case <-ctx.Done():
			s.setState(StateStopped, 0)
			return
		case <-time.After(backoff):
		}
		if backoff *= 2; backoff > cfg.MaxBackoff {
			backoff = cfg.MaxBackoff
		}
		next, serr := s.spawn(ctx, cfg)
		if serr != nil {
			cfg.Logf("supervisor: restart failed: %v", serr)
			// An instantly-dead incarnation: the next iteration records the
			// crash, applies the MaxCrashes limit and backs off again.
			next = &running{wait: func() error { return serr }, at: time.Now()}
		} else {
			s.mu.Lock()
			s.rest++
			s.mu.Unlock()
		}
		cur = next
	}
}

func exitText(err error) string {
	if err == nil {
		return "exit status 0"
	}
	return err.Error()
}
