package fileuse

import (
	"errors"
	"testing"
)

func TestRetryReturnsOtherErrorsAtOnce(t *testing.T) {
	calls, want := 0, errors.New("no such disk")
	if err := Retry(func() error { calls++; return want }); err != want || calls != 1 {
		t.Errorf("%v after %d calls", err, calls)
	}
	if err := Retry(func() error { calls++; return nil }); err != nil || calls != 2 {
		t.Errorf("%v after %d calls", err, calls)
	}
}
