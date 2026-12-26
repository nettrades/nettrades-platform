package main

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func call(t *testing.T, args ...string) (string, error) {
	t.Helper()
	var out bytes.Buffer
	err := run(t.Context(), args, &out)
	return out.String(), err
}

func TestHelpAndWrongCommands(t *testing.T) {
	for _, args := range [][]string{nil, {"help"}, {"--help"}, {"run", "--help"}} {
		if out, err := call(t, args...); err != nil || !strings.Contains(out, "usage:") {
			t.Errorf("%v: %v %s", args, err, out)
		}
	}
	policy := "--policy=" + filepath.Join(t.TempDir(), "none.json")
	for _, args := range [][]string{
		{"update", policy}, {"run", policy, "--dry-run"}, {"rollback", policy, "--from=x"},
		{"run", policy, "now"}, {"upgrade", "--fast"}, {"verify"},
		{"run", policy, "--major"}, {"withdraw", policy, "--from=x"}, {"withdraw", policy, "2"},
		{"approve", policy}, {"approve", policy, "2.0"}, {"approve", policy, "0"}, {"approve", policy, "2", "3"},
	} {
		if _, err := call(t, args...); err == nil {
			t.Errorf("%v was accepted", args)
		}
	}
}

func TestStatusOfANewInstallation(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "VERSION"), []byte("1.2.3\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	args := []string{"status", "--root=" + root, "--state=" + filepath.Join(root, "state"), "--policy=" + filepath.Join(root, "none.json")}
	out, err := call(t, args...)
	if err != nil || !strings.Contains(out, "1.2.3") || !strings.Contains(out, "between 02:00 and 04:00") {
		t.Fatalf("%v %s", err, out)
	}
	if out, err = call(t, append(args, "--json")...); err != nil || !strings.Contains(out, `"installed": "1.2.3"`) {
		t.Fatalf("%v %s", err, out)
	}
	if _, err := os.Stat(filepath.Join(root, "state")); !os.IsNotExist(err) {
		t.Fatal("status wrote something")
	}
}

func TestStatusShowsAMajorVersionThatWaits(t *testing.T) {
	root := t.TempDir()
	state := `{"next":{"version":"2.0.0","published":"2027-03-01T00:00:00Z","changes":["Sign-in looks different."],"result":"it waits"}%s}`
	for name, text := range map[string]string{"VERSION": "1.2.3\n", "state/state.json": fmt.Sprintf(state, "")} {
		if err := os.MkdirAll(filepath.Dir(filepath.Join(root, name)), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(root, name), []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	args := []string{"status", "--root=" + root, "--state=" + filepath.Join(root, "state"), "--policy=" + filepath.Join(root, "none.json")}
	out, err := call(t, args...)
	for _, want := range []string{"2.0.0 of 2027-03-01: it waits", "- Sign-in looks different.", "scripts/nettrades updates approve 2"} {
		if err != nil || !strings.Contains(out, want) {
			t.Errorf("%q is missing: %v\n%s", want, err, out)
		}
	}
	approved := fmt.Sprintf(state, `,"approval":{"major":2,"at":"2027-03-02T10:00:00Z","by":"ada"}`)
	if err := os.WriteFile(filepath.Join(root, "state", "state.json"), []byte(approved), 0o600); err != nil {
		t.Fatal(err)
	}
	if out, err = call(t, args...); err != nil || !strings.Contains(out, "version 2 by ada") || strings.Contains(out, "To approve") {
		t.Errorf("%v\n%s", err, out)
	}
}
