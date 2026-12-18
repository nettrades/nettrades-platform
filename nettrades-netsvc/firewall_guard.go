package main

// =============================================================================
// firewall_guard.go — keep checking the GPU worker's firewall rule (#233)
// =============================================================================
// rpc-server starts only behind the rule that admits the Coordinator alone
// (checkWorkerNetwork, #196). While it runs, firewallGuard checks the rule
// again every 30 seconds:
//   - as root, a rule that fails the check is loaded again once
//     (firewallReload), then checked again;
//   - a check that still fails stops every rpc-server (Workers.Halt), which
//     also withdraws them from the heartbeat. They stay stopped until the
//     daemon is restarted, which checks the rule again before it starts
//     them.
//
// The last check is in GET /health ("worker_firewall").
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

import (
	"context"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/worker"
)

// firewallGuardInterval is how often a running worker checks its rule.
const firewallGuardInterval = 30 * time.Second

type firewallGuard struct {
	check    func(context.Context) error // the same check as at start
	repair   func(context.Context) error // load the rule again; nil without root
	halt     func(reason string)         // stop every rpc-server
	interval time.Duration
	logf     func(string, ...any)

	mu        sync.Mutex
	checkedAt time.Time
	lastErr   string
	reloads   int
}

// Run checks every interval until a check fails (it then halts the workers
// and returns) or ctx ends.
func (g *firewallGuard) Run(ctx context.Context) {
	t := time.NewTicker(g.interval)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			if !g.checkOnce(ctx) {
				return
			}
		}
	}
}

// checkOnce runs one check, with one reload as root. It returns false when
// it halted the workers.
func (g *firewallGuard) checkOnce(ctx context.Context) bool {
	err := g.check(ctx)
	if err != nil && ctx.Err() != nil {
		return true // the daemon is stopping: not a firewall problem
	}
	if err != nil && g.repair != nil {
		g.logf("worker: the firewall rule failed its check (%v); loading it again", err)
		if rerr := g.repair(ctx); rerr != nil {
			err = rerr
		} else {
			g.mu.Lock()
			g.reloads++
			g.mu.Unlock()
			err = g.check(ctx)
		}
	}
	g.mu.Lock()
	g.checkedAt = time.Now().UTC()
	g.lastErr = ""
	if err != nil {
		g.lastErr = err.Error()
	}
	g.mu.Unlock()
	if err == nil {
		return true
	}
	reason := "the firewall rule for the rpc-server ports can't be confirmed: " + err.Error()
	g.logf("worker: stopping every rpc-server: %s. Restore the rule (nettrades-netsvc firewall apply ... --persist), then restart the service.", reason)
	g.halt(reason)
	return false
}

// Status is the last check, for GET /health.
func (g *firewallGuard) Status() map[string]any {
	g.mu.Lock()
	defer g.mu.Unlock()
	at := ""
	if !g.checkedAt.IsZero() {
		at = g.checkedAt.Format(time.RFC3339)
	}
	return map[string]any{
		"checked_at": at,
		"ok":         !g.checkedAt.IsZero() && g.lastErr == "",
		"error":      g.lastErr,
		"reloads":    g.reloads,
	}
}

// newWorkerFirewallGuard is the guard for running workers w, which
// startWorkers has just started after the same check passed.
func newWorkerFirewallGuard(o options, w *worker.Workers, logf func(string, ...any)) (*firewallGuard, error) {
	allow, err := workerAllow(o)
	if err != nil {
		return nil, err
	}
	n := len(w.Procs)
	g := &firewallGuard{
		check:     func(ctx context.Context) error { return firewallCheck(ctx, allow, o.RPCPort, n) },
		halt:      w.Halt,
		interval:  firewallGuardInterval,
		logf:      logf,
		checkedAt: time.Now().UTC(), // the check in startWorkers
	}
	if isRoot() {
		g.repair = func(ctx context.Context) error { return firewallReload(ctx, allow, o.RPCPort, n) }
	}
	return g, nil
}
