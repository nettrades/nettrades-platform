package main

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"
)

// fakeLink records what the drain sequence did, in order.
type fakeLink struct {
	mu     sync.Mutex
	events *[]string
	err    error
}

func (f *fakeLink) Drain(context.Context) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	*f.events = append(*f.events, "drain")
	return f.err
}

func recorder() (*[]string, func(time.Duration), func(string, ...any)) {
	var mu sync.Mutex
	events := []string{}
	sleep := func(d time.Duration) {
		mu.Lock()
		defer mu.Unlock()
		events = append(events, "sleep "+d.String())
	}
	logf := func(string, ...any) {}
	return &events, sleep, logf
}

func closed() <-chan struct{} {
	c := make(chan struct{})
	close(c)
	return c
}

func TestDrainTellsTheCoordinatorThenWaitsTheGrace(t *testing.T) {
	events, sleep, logf := recorder()
	link := &fakeLink{events: events}
	done := make(chan struct{})
	go func() {
		time.Sleep(20 * time.Millisecond)
		*events = append(*events, "link stopped")
		close(done)
	}()
	workerDrain{link: link, linkDone: done, grace: 30 * time.Second, halted: func() string { return "" }, sleep: sleep, logf: logf}.run()
	want := []string{"link stopped", "drain", "sleep 30s"}
	if strings.Join(*events, ",") != strings.Join(want, ",") {
		// The draining beat must come after the last ordinary beat, or an
		// ordinary beat could mark the worker available again.
		t.Fatalf("events = %v, want %v", *events, want)
	}
}

func TestDrainStillWaitsWhenTheCoordinatorCannotBeTold(t *testing.T) {
	// Work already on rpc-server can still finish in the grace even if the
	// Coordinator didn't hear about the drain.
	events, sleep, _ := recorder()
	var logged []string
	logf := func(f string, a ...any) { logged = append(logged, f) }
	link := &fakeLink{events: events, err: errors.New("connection refused")}
	workerDrain{link: link, linkDone: closed(), grace: 5 * time.Second, halted: func() string { return "" }, sleep: sleep, logf: logf}.run()
	if strings.Join(*events, ",") != "drain,sleep 5s" {
		t.Fatalf("events = %v", *events)
	}
	if !strings.Contains(strings.Join(logged, "\n"), "WARNING") {
		t.Fatalf("a failed drain heartbeat must be logged as a warning: %v", logged)
	}
}

func TestDrainSkipsTheGraceWhenRPCServerHasAlreadyStopped(t *testing.T) {
	events, sleep, logf := recorder()
	link := &fakeLink{events: events}
	workerDrain{link: link, linkDone: closed(), grace: 30 * time.Second, halted: func() string { return "firewall rule missing" }, sleep: sleep, logf: logf}.run()
	if strings.Join(*events, ",") != "drain" {
		t.Fatalf("events = %v: no grace when there is nothing left to finish", *events)
	}
}

func TestDrainWithNoGraceStillTellsTheCoordinator(t *testing.T) {
	events, sleep, logf := recorder()
	link := &fakeLink{events: events}
	workerDrain{link: link, linkDone: closed(), grace: 0, halted: func() string { return "" }, sleep: sleep, logf: logf}.run()
	if strings.Join(*events, ",") != "drain" {
		t.Fatalf("events = %v", *events)
	}
}

func TestDrainWithoutACoordinatorDoesNothing(t *testing.T) {
	// No Coordinator knows this worker's addresses, so no one sends it work.
	events, sleep, logf := recorder()
	workerDrain{link: nil, linkDone: nil, grace: 30 * time.Second, halted: func() string { return "" }, sleep: sleep, logf: logf}.run()
	if len(*events) != 0 {
		t.Fatalf("events = %v", *events)
	}
}

func TestDrainDoesNotWaitForeverForTheHeartbeatLoop(t *testing.T) {
	events, sleep, logf := recorder()
	link := &fakeLink{events: events}
	never := make(chan struct{})
	start := time.Now()
	workerDrain{link: link, linkDone: never, linkWait: 30 * time.Millisecond, grace: time.Second, halted: func() string { return "" }, sleep: sleep, logf: logf}.run()
	if time.Since(start) > 2*time.Second {
		t.Fatal("the wait for the heartbeat loop must be bounded")
	}
	if strings.Join(*events, ",") != "drain,sleep 1s" {
		t.Fatalf("events = %v", *events)
	}
}

func TestDrainGraceUnderTheWindowsServiceManager(t *testing.T) {
	// The Windows preshutdown window (30 s) has no room for a grace on top
	// of stopping the engine and rpc-server; the beat is still sent.
	if g := drainGrace(options{Role: "worker", DrainSeconds: 30, Service: true}); g != 0 {
		t.Fatalf("grace under the Windows service manager = %v, want 0", g)
	}
	if g := drainGrace(options{Role: "worker", DrainSeconds: 30}); g != 30*time.Second {
		t.Fatalf("grace = %v, want 30s", g)
	}
}

func TestDrainSecondsOption(t *testing.T) {
	o, err := parseRunArgs([]string{"--role", "worker", "--rpc-host", "10.8.0.5"})
	if err != nil || o.DrainSeconds != 30 {
		t.Fatalf("default: %+v %v", o.DrainSeconds, err)
	}
	if o, err := parseRunArgs([]string{"--role", "worker", "--rpc-host", "10.8.0.5", "--drain-seconds", "0"}); err != nil || o.DrainSeconds != 0 {
		t.Fatalf("0 switches the grace off: %v %v", o.DrainSeconds, err)
	}
	if o, err := parseRunArgs([]string{"--role", "worker", "--rpc-host", "10.8.0.5", "--drain-seconds", "40"}); err != nil || o.DrainSeconds != 40 {
		t.Fatalf("40 is the longest grace: %v %v", o.DrainSeconds, err)
	}
	for _, bad := range []string{"-1", "41"} {
		if _, err := parseRunArgs([]string{"--role", "worker", "--rpc-host", "10.8.0.5", "--drain-seconds", bad}); err == nil {
			t.Fatalf("--drain-seconds %s must be refused", bad)
		}
	}
	if _, err := installRunArgs("/opt/nettrades/node", []string{"--drain-seconds", "10"}, func(string) bool { return true }); err == nil || !strings.Contains(err.Error(), "--role worker") {
		t.Fatalf("--drain-seconds on a node must be refused at install: %v", err)
	}
}
