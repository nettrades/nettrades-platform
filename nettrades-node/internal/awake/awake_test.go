package awake

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// world is a computer whose state a test changes.
type world struct {
	busy, off, battery, refuses atomic.Bool
	held, taken                 atomic.Int32
	mu                          sync.Mutex
	log                         []string
}

func (w *world) keeper() *Keeper {
	return &Keeper{
		Busy: w.busy.Load, Wanted: func() bool { return !w.off.Load() }, OnBattery: w.battery.Load,
		Every: time.Millisecond,
		Hold: func() (func(), error) {
			if w.refuses.Load() {
				return nil, errors.New("access denied")
			}
			w.taken.Add(1)
			w.held.Add(1)
			return func() { w.held.Add(-1) }, nil
		},
		Logf: func(f string, a ...any) {
			w.mu.Lock()
			defer w.mu.Unlock()
			w.log = append(w.log, fmt.Sprintf(f, a...))
		},
	}
}

func start(t *testing.T, k *Keeper) (stop func()) {
	t.Helper()
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { k.Run(ctx); close(done) }()
	stop = func() { cancel(); <-done }
	t.Cleanup(stop)
	return stop
}

func until(t *testing.T, what string, ok func() bool) {
	t.Helper()
	for end := time.Now().Add(10 * time.Second); !ok(); time.Sleep(time.Millisecond) {
		if time.Now().After(end) {
			t.Fatalf("never: %s", what)
		}
	}
}

// while runs for some looks, and fails when bad is ever true.
func while(t *testing.T, what string, bad func() bool) {
	t.Helper()
	for range 30 {
		if bad() {
			t.Fatal(what)
		}
		time.Sleep(time.Millisecond)
	}
}

func TestTheComputerStaysAwakeOnlyWhileThereIsWork(t *testing.T) {
	w := &world{}
	k := w.keeper()
	stop := start(t, k)
	while(t, "kept awake without work", k.Holds)
	w.busy.Store(true)
	until(t, "awake", k.Holds)
	while(t, "asked for more than once", func() bool { return w.taken.Load() != 1 || w.held.Load() != 1 })
	w.busy.Store(false)
	until(t, "may sleep again", func() bool { return !k.Holds() && w.held.Load() == 0 })
	// The end of the NODE lets it sleep too.
	w.busy.Store(true)
	until(t, "awake again", k.Holds)
	stop()
	if w.held.Load() != 0 || k.Holds() {
		t.Error("still kept awake after the end")
	}
}

func TestNotOnBatteryAndNotWhenThePersonTurnedItOff(t *testing.T) {
	for name, flag := range map[string]func(*world) *atomic.Bool{
		"battery": func(w *world) *atomic.Bool { return &w.battery },
		"off":     func(w *world) *atomic.Bool { return &w.off },
	} {
		t.Run(name, func(t *testing.T) {
			w := &world{}
			k := w.keeper()
			w.busy.Store(true)
			flag(w).Store(true)
			start(t, k)
			while(t, "kept awake", k.Holds)
			flag(w).Store(false)
			until(t, "awake", k.Holds)
			flag(w).Store(true) // during the work
			until(t, "may sleep", func() bool { return !k.Holds() })
		})
	}
}

func TestARefusalIsSaidOnceAndTriedAgain(t *testing.T) {
	w := &world{}
	k := w.keeper()
	w.busy.Store(true)
	w.refuses.Store(true)
	start(t, k)
	said := func() int { w.mu.Lock(); defer w.mu.Unlock(); return len(w.log) }
	until(t, "said", func() bool { return said() == 1 })
	while(t, "said again, or held", func() bool { return said() > 1 || k.Holds() })
	if !strings.Contains(w.log[0], "access denied") {
		t.Error(w.log[0])
	}
	w.refuses.Store(false)
	until(t, "awake", k.Holds)
}
