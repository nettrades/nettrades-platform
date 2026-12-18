package main

import (
	"context"
	"errors"
	"fmt"
	"net/netip"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/worker"
)

// guardFor is a firewallGuard with fakes, recording halts.
func guardFor(check func() error, repair func() error) (*firewallGuard, *[]string) {
	var mu sync.Mutex
	halts := []string{}
	g := &firewallGuard{
		check: func(context.Context) error { return check() },
		halt: func(reason string) {
			mu.Lock()
			defer mu.Unlock()
			halts = append(halts, reason)
		},
		interval: time.Millisecond,
		logf:     func(string, ...any) {},
	}
	if repair != nil {
		g.repair = func(context.Context) error { return repair() }
	}
	return g, &halts
}

// A rule that is in place keeps rpc-server running, and /health says so.
func TestFirewallGuardKeepsWorkersWhileTheRuleHolds(t *testing.T) {
	g, halts := guardFor(func() error { return nil }, nil)
	if !g.checkOnce(context.Background()) {
		t.Fatal("the guard stopped with the rule in place")
	}
	if len(*halts) != 0 {
		t.Fatalf("halted: %v", *halts)
	}
	st := g.Status()
	if st["ok"] != true || st["checked_at"] == "" || st["error"] != "" {
		t.Fatalf("status %v", st)
	}
}

// Without root nothing can be repaired: a failed check stops rpc-server.
func TestFirewallGuardHaltsWhenTheRuleIsGone(t *testing.T) {
	g, halts := guardFor(func() error { return errors.New("rpcfw: no firewall rule") }, nil)
	if g.checkOnce(context.Background()) {
		t.Fatal("the guard went on without the rule")
	}
	if len(*halts) != 1 || !strings.Contains((*halts)[0], "no firewall rule") {
		t.Fatalf("halts %v", *halts)
	}
	if st := g.Status(); st["ok"] != false || !strings.Contains(st["error"].(string), "no firewall rule") {
		t.Fatalf("status %v", st)
	}
}

// As root, a rule that can be reloaded is reloaded, and rpc-server runs on.
func TestFirewallGuardReloadsTheRuleAsRoot(t *testing.T) {
	loaded := false
	g, halts := guardFor(func() error {
		if !loaded {
			return errors.New("rpcfw: no firewall rule")
		}
		return nil
	}, func() error { loaded = true; return nil })
	if !g.checkOnce(context.Background()) || len(*halts) != 0 {
		t.Fatalf("the guard stopped although the rule was reloaded: %v", *halts)
	}
	if st := g.Status(); st["ok"] != true || st["reloads"] != 1 {
		t.Fatalf("status %v", st)
	}
}

// A reload that fails, or that does not bring the rule back, stops
// rpc-server.
func TestFirewallGuardHaltsWhenTheReloadFails(t *testing.T) {
	for name, repair := range map[string]func() error{
		"reload fails":       func() error { return errors.New("nft: permission denied") },
		"rule still missing": func() error { return nil },
	} {
		g, halts := guardFor(func() error { return errors.New("rpcfw: no firewall rule") }, repair)
		if g.checkOnce(context.Background()) || len(*halts) != 1 {
			t.Errorf("%s: went on (halts %v)", name, *halts)
		}
	}
}

// Run checks until the rule fails, halts once, and returns; it also ends
// with its context.
func TestFirewallGuardRun(t *testing.T) {
	n := 0
	g, halts := guardFor(func() error {
		n++
		if n >= 3 {
			return errors.New("rpcfw: no firewall rule")
		}
		return nil
	}, nil)
	done := make(chan struct{})
	go func() { g.Run(context.Background()); close(done) }()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("Run did not return after halting")
	}
	if n != 3 || len(*halts) != 1 {
		t.Fatalf("checks %d, halts %v", n, *halts)
	}

	g2, _ := guardFor(func() error { return nil }, nil)
	ctx, cancel := context.WithCancel(context.Background())
	done2 := make(chan struct{})
	go func() { g2.Run(ctx); close(done2) }()
	cancel()
	select {
	case <-done2:
	case <-time.After(5 * time.Second):
		t.Fatal("Run did not end with its context")
	}
}

// The daemon's guard checks the worker's own rule, and a failed check
// withdraws its rpc-server addresses from the heartbeat (#233).
func TestWorkerGuardWithdrawsTheBackendsWhenTheRuleFails(t *testing.T) {
	o := workerOptions(t)
	o.RPCAllow = "10.44.0.1"
	w := &worker.Workers{Host: o.RPCHost, Procs: []worker.Proc{{Port: 50052, Device: "cpu"}}}
	var asked []string
	fail := false
	oldCheck, oldRoot := firewallCheck, isRoot
	defer func() { firewallCheck, isRoot = oldCheck, oldRoot }()
	isRoot = func() bool { return false }
	firewallCheck = func(_ context.Context, allow netip.Addr, first, count int) error {
		asked = append(asked, fmt.Sprintf("%s %d+%d", allow, first, count))
		if fail {
			return errors.New("rpcfw: no firewall rule")
		}
		return nil
	}
	g, err := newWorkerFirewallGuard(o, w, func(string, ...any) {})
	if err != nil {
		t.Fatal(err)
	}
	if g.repair != nil {
		t.Error("a guard without root must not try to reload the rule")
	}
	if st := g.Status(); st["ok"] != true {
		t.Errorf("the start check passed, so the status is ok: %v", st)
	}
	if !g.checkOnce(context.Background()) || len(w.Backends()) != 1 {
		t.Fatal("stopped with the rule in place")
	}
	fail = true
	if g.checkOnce(context.Background()) {
		t.Fatal("went on without the rule")
	}
	if len(w.Backends()) != 0 || w.Halted() == "" {
		t.Fatalf("still offered: %v (halted %q)", w.Backends(), w.Halted())
	}
	if asked[0] != "10.44.0.1 50052+1" {
		t.Errorf("checked %v", asked)
	}
}
