package main

import (
	"bytes"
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
