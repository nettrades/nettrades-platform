package presence

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestADoubtCountsAsSomebody(t *testing.T) {
	w := &Watch{Look: func(context.Context) (bool, error) { return false, errors.New("no answer") }}
	if !w.Somebody(context.Background()) {
		t.Error("a computer that can't be asked looks free")
	}
}

// It is asked every two seconds at most, and somebody who comes back is seen.
func TestWhoComesBackIsSeen(t *testing.T) {
	now, asked, there := time.Now(), 0, false
	w := &Watch{
		Now:  func() time.Time { return now },
		Look: func(context.Context) (bool, error) { asked++; return there, nil },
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
	somebody, err := atThisComputer(context.Background())
	if err != nil && !somebody {
		t.Errorf("an error (%v), and nobody is there", err)
	}
	t.Logf("somebody=%v err=%v", somebody, err != nil)
}
