package presence

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestADoubtCountsAsSomebody(t *testing.T) {
	w := &Watch{Look: func(context.Context) (State, error) { return State{}, errors.New("no answer") }}
	if !w.Somebody(context.Background()) {
		t.Error("a computer that can't be asked looks free")
	}
}

// It is asked every two seconds at most, and somebody who comes back is seen.
func TestWhoComesBackIsSeen(t *testing.T) {
	now, asked, there := time.Now(), 0, false
	w := &Watch{
		Now:  func() time.Time { return now },
		Look: func(context.Context) (State, error) { asked++; return State{Somebody: there}, nil },
	}
	for range 5 {
		if w.Somebody(context.Background()) {
			t.Fatal("somebody is at an empty computer")
		}
	}
	if asked != 1 {
		t.Errorf("asked %d times in one moment", asked)
	}
	there = true
	now = now.Add(fresh)
	if !w.Somebody(context.Background()) {
		t.Error("who comes back isn't seen")
	}
}

// The real computer that runs the tests answers, or there is somebody.
func TestThisComputer(t *testing.T) {
	s, err := atThisComputer(context.Background())
	if err != nil && !s.Somebody {
		t.Errorf("an error (%v), and nobody is there", err)
	}
	t.Logf("somebody=%v err=%v", s.Somebody, err != nil)
}

// Who walks away without locking the screen counts as gone after a while.
func TestWhoWalkedAwayIsGone(t *testing.T) {
	for name, c := range map[string]struct {
		state State
		want  bool
	}{
		"reads for ten minutes":    {State{Somebody: true, Idle: 10 * time.Minute}, true},
		"away for a quarter":       {State{Somebody: true, Idle: 15 * time.Minute}, false},
		"away, and a film is on":   {State{Somebody: true, Idle: time.Hour, KeptOn: true}, true},
		"no time is known":         {State{Somebody: true}, true},
		"locked while music plays": {State{KeptOn: true}, false},
	} {
		w := &Watch{Look: func(context.Context) (State, error) { return c.state, nil }}
		if got := w.Somebody(context.Background()); got != c.want {
			t.Errorf("%s: somebody=%v", name, got)
		}
	}
	w := &Watch{
		Look: func(context.Context) (State, error) { return State{Somebody: true, Idle: 10 * time.Minute}, nil },
		Away: func() time.Duration { return 5 * time.Minute },
	}
	if w.Somebody(context.Background()) {
		t.Error("the time that the person chose doesn't count")
	}
}

// Windows: the Launcher reports it. A Launcher that stopped says nothing.
func TestTheReportOfTheLauncher(t *testing.T) {
	now := time.Now()
	w := &Watch{
		Now:  func() time.Time { return now },
		Look: func(context.Context) (State, error) { return State{Somebody: true}, nil },
	}
	there := func() bool { return w.Somebody(context.Background()) }
	if !there() {
		t.Fatal("without a report nobody is there")
	}
	now = now.Add(fresh)
	w.Report(time.Hour)
	if there() {
		t.Error("the report doesn't count")
	}
	w.Report(0)
	if !there() {
		t.Error("who comes back has to wait")
	}
	w.Report(time.Hour)
	now = now.Add(reportCounts)
	if !there() {
		t.Error("an old report still counts")
	}
}
