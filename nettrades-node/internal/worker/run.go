package worker

import (
	"context"
	"io"
	"os"
	"os/exec"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/supervisor"
)

// Workers are the running rpc-server processes.
type Workers struct {
	Host  string
	Procs []Proc
	// Left are the cards that do nothing, because this computer has too little
	// memory of its own for more processes (FitMemory).
	Left []string
	// Cache keeps the parts of models; nil without one. Somebody has to Run it.
	Cache *Cache
	sups  []*supervisor.Supervisor

	mu     sync.Mutex
	halted string // why Halt stopped rpc-server; "" while it runs
}

// ProcStatus is one rpc-server's state, for GET /health.
type ProcStatus struct {
	Device string `json:"device"`
	Port   int    `json:"port"`
	State  string `json:"state"`
	PID    int    `json:"pid,omitempty"`
}

// Start starts one supervised rpc-server per planned process. prepare (from
// AccountFor, may be nil) runs each under its own account. Every process
// gets the host safety memory cap (#171) on each start, including restarts
// after a crash. Output goes to out, continuously, so a full pipe can never
// block rpc-server (the problem the retired Python agent had on 2026-10-28).
//
// With a cache (may be nil), every process keeps the parts of models that it
// gets, but only after all that is there has been checked (cache.go).
func Start(ctx context.Context, bin, host string, procs []Proc, prepare func(*exec.Cmd), cache *Cache, out io.Writer, logf func(string, ...any)) (*Workers, error) {
	w := &Workers{Host: host, Procs: procs}
	total := hostsafety.TotalRAM()
	for _, p := range procs {
		p := p
		s := supervisor.New(supervisor.Config{
			Path:   bin,
			Args:   p.Args,
			Env:    os.Environ(),
			Stdout: out,
			Stderr: out,
			Logf:   logf,
			Prepare: func(cmd *exec.Cmd) {
				if prepare != nil {
					prepare(cmd)
				}
				if cache == nil {
					return
				}
				if err := cache.Settle(ctx); err != nil {
					logf("WARNING: %v. rpc-server starts without the parts that it kept", err)
					return
				}
				cmd.Args = append(cmd.Args, "-c")
			},
			OnStart: func(pid int) error { return hostsafety.ApplyToEngine(pid, total) },
		})
		if err := s.Start(ctx); err != nil {
			w.Stop()
			return nil, err
		}
		w.sups = append(w.sups, s)
		logf("worker: rpc-server for %s listening on %s port %d", p.Device, host, p.Port)
	}
	return w, nil
}

// Status reports each rpc-server.
func (w *Workers) Status() []ProcStatus {
	out := make([]ProcStatus, 0, len(w.sups))
	for i, s := range w.sups {
		st := s.Status()
		out = append(out, ProcStatus{Device: w.Procs[i].Device, Port: w.Procs[i].Port, State: string(st.State), PID: st.PID})
	}
	return out
}

// Backends are the addresses for the heartbeat; none once halted, so the
// Coordinator sends no more work.
func (w *Workers) Backends() []string {
	if w.Halted() != "" {
		return nil
	}
	return Backends(w.Host, w.Procs)
}

// Halt stops every rpc-server until the daemon is restarted, and records
// why (the first reason is kept). Used when the firewall rule that admits
// only the Coordinator can no longer be confirmed (#233).
func (w *Workers) Halt(reason string) {
	w.mu.Lock()
	if w.halted == "" {
		w.halted = reason
	}
	w.mu.Unlock()
	w.Stop()
}

// Halted is why Halt stopped rpc-server, or "".
func (w *Workers) Halted() string {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.halted
}

// Stop stops every rpc-server, each within its own time limit.
func (w *Workers) Stop() {
	var wg sync.WaitGroup
	for _, s := range w.sups {
		wg.Add(1)
		go func(s *supervisor.Supervisor) {
			defer wg.Done()
			ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
			defer cancel()
			_ = s.Stop(ctx)
		}(s)
	}
	wg.Wait()
}
