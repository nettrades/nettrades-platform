package worker

import (
	"context"
	"io"
	"os"
	"os/exec"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/hostsafety"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/supervisor"
)

// Workers are the running rpc-server processes.
type Workers struct {
	Host  string
	Procs []Proc
	sups  []*supervisor.Supervisor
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
// block rpc-server (the problem seen with spoke-agent.py on 2026-10-28).
func Start(ctx context.Context, bin, host string, procs []Proc, prepare func(*exec.Cmd), out io.Writer, logf func(string, ...any)) (*Workers, error) {
	w := &Workers{Host: host, Procs: procs}
	total := hostsafety.TotalRAM()
	for _, p := range procs {
		p := p
		s := supervisor.New(supervisor.Config{
			Path:    bin,
			Args:    p.Args,
			Env:     append(os.Environ(), p.Env...),
			Stdout:  out,
			Stderr:  out,
			Logf:    logf,
			Prepare: prepare,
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

// Backends are the addresses for the heartbeat.
func (w *Workers) Backends() []string { return Backends(w.Host, w.Procs) }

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
