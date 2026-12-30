//go:build !windows

package awake

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// A stand-in for systemd-inhibit and caffeinate: it runs what it is given.
func program(t *testing.T, script string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "keep")
	if err := os.WriteFile(path, []byte("#!/bin/sh\n"+script+"\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestTheProgramRunsUntilItIsReleased(t *testing.T) {
	ended := filepath.Join(t.TempDir(), "ended")
	release, err := holdWith(program(t, `"$@"; echo yes > "`+ended+`"`), "cat")
	if err != nil {
		t.Fatal(err)
	}
	time.Sleep(100 * time.Millisecond)
	if _, err := os.Stat(ended); err == nil {
		t.Fatal("it ended by itself")
	}
	release()
	if _, err := os.Stat(ended); err != nil {
		t.Error("it didn't end before release returned")
	}
}

func TestAProgramThatMayNotSaysWhy(t *testing.T) {
	_, err := holdWith(program(t, "echo 'Failed to inhibit: Access denied' >&2; exit 1"), "cat")
	if err == nil || !strings.Contains(err.Error(), "Access denied") {
		t.Error(err)
	}
	if _, err := holdWith(filepath.Join(t.TempDir(), "none")); err == nil {
		t.Error("a program that isn't there was started")
	}
}
