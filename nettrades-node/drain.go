package main

// =============================================================================
// drain.go — a GPU worker that is stopping lets its work finish (#322)
// =============================================================================
// A Coordinator spreads one model over several GPU workers (ADR-024): each
// generation needs every one of them. If a worker's rpc-server stops in the
// middle of a generation, that answer is lost and the person has to ask
// again. So when the daemon is asked to stop in the worker role (systemd
// stop, a shutdown, Ctrl+C, POST /v1/shutdown), it drains first:
//
//  1. It waits for the heartbeat loop to return (at most drainLinkWait),
//     so no ordinary heartbeat can follow the draining one and mark the
//     worker available again.
//  2. It sends one heartbeat marked "draining": true (coordlink Drain). The
//     Coordinator marks the worker unavailable and sends it no new work
//     (src/core/node_health.py, record_heartbeat).
//  3. It waits the grace, --drain-seconds (default 30), while rpc-server
//     keeps running, so work already on it can finish. The firewall check
//     keeps running too: rpc-server is still stopped at once if the rule
//     that admits only the Coordinator can't be confirmed.
//  4. Then the usual stop: llama-server, the API, and rpc-server.
//
// A failed draining heartbeat is logged and the grace still applies: work
// already on rpc-server can finish even if the Coordinator wasn't told. The
// grace is skipped when rpc-server has already been stopped (Halted), and
// when no Coordinator is enrolled (no one knows this worker's addresses).
// Under the Windows service manager there is no grace: its preshutdown
// window (30 s, service_windows.go) has no room for it. The draining
// heartbeat is still sent.
//
// Work still running when the grace ends is lost; llama.cpp can't hand a
// generation over to another worker.
//
// The service managers allow for it: the systemd units have
// TimeoutStopSec=90 (install-spoke.sh, internal/svcreg) and the LaunchAgent
// ExitTimeOut 90. Worst case: drainLinkWait + drainBeatWait + 30 s grace,
// then the usual stop budgets (daemon.go) and rpc-server's 15 s.
//
// The retired Python GPU worker agent did the same; this
// replaces it.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

import (
	"context"
	"time"
)

const (
	// DefaultDrainSeconds is the default grace, --drain-seconds.
	DefaultDrainSeconds = 30
	// MaxDrainSeconds is the longest grace --drain-seconds accepts. The
	// service managers' stop timeouts are 90 s, and the rest of the stop
	// can take 45 s (drainLinkWait 5 + drainBeatWait 5 + engineStopBudget
	// 15 + downloadStopBudget 5 + rpc-server 15), so 40 leaves 5 s spare.
	MaxDrainSeconds = 40
	// drainLinkWait bounds the wait for the heartbeat loop to return. A
	// beat in flight is cancelled with the run context, so it is short.
	drainLinkWait = 5 * time.Second
	// drainBeatWait bounds the draining heartbeat.
	drainBeatWait = 5 * time.Second
)

// drainer sends the draining heartbeat (coordlink.Heartbeater).
type drainer interface {
	Drain(ctx context.Context) error
}

// workerDrain is one drain of a stopping GPU worker (see the file comment).
type workerDrain struct {
	link     drainer         // nil when no Coordinator is enrolled
	linkDone <-chan struct{} // closed when the heartbeat loop has returned
	grace    time.Duration   // from drainGrace
	halted   func() string   // why rpc-server was stopped already, or ""
	linkWait time.Duration   // 0 means drainLinkWait
	beatWait time.Duration   // 0 means drainBeatWait
	sleep    func(time.Duration)
	logf     func(string, ...any)
}

// drainGrace is the grace for these options: --drain-seconds, or none under
// the Windows service manager.
func drainGrace(o options) time.Duration {
	if o.Service {
		return 0
	}
	return time.Duration(o.DrainSeconds) * time.Second
}

// run drains: the draining heartbeat, then the grace. It always returns;
// every step is bounded.
func (d workerDrain) run() {
	if d.link == nil {
		return
	}
	linkWait, beatWait, sleep := d.linkWait, d.beatWait, d.sleep
	if linkWait <= 0 {
		linkWait = drainLinkWait
	}
	if beatWait <= 0 {
		beatWait = drainBeatWait
	}
	if sleep == nil {
		sleep = time.Sleep
	}
	if d.linkDone != nil {
		select {
		case <-d.linkDone:
		case <-time.After(linkWait):
			d.logf("WARNING: drain: the heartbeat loop didn't stop within %s; sending the draining heartbeat anyway", linkWait)
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), beatWait)
	err := d.link.Drain(ctx)
	cancel()
	if err != nil {
		d.logf("WARNING: drain: the Coordinator wasn't told this GPU worker is stopping (%v); it stops sending work once heartbeats stop", err)
	} else {
		d.logf("drain: the Coordinator sends this GPU worker no new work")
	}
	if why := d.halted(); why != "" {
		d.logf("drain: rpc-server has already stopped (%s); no grace", why)
		return
	}
	if d.grace <= 0 {
		return
	}
	d.logf("drain: waiting %s for work already on rpc-server to finish (--drain-seconds)", d.grace)
	sleep(d.grace)
}
