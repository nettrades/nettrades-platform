package python

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python/pythontest"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/sandbox"
)

func TestMain(m *testing.M) {
	code := m.Run()
	pythontest.Clean()
	os.Exit(code)
}

// room is for the runs at the same time: each takes half a gigabyte.
var room = make(chan struct{}, 4)

func aRunner(t *testing.T) *Runner {
	t.Helper()
	t.Parallel()
	room <- struct{}{}
	t.Cleanup(func() { <-room })
	zip, self := pythontest.Zip(t), pythontest.Program(t)
	r := &Runner{Self: self, Python: zip, Folder: filepath.Join(t.TempDir(), "runs")}
	if level := sandbox.Detect(true); level == sandbox.LevelFull || level == sandbox.LevelPartial {
		r.Prepare = func(cmd *exec.Cmd, work string) {
			p := sandbox.AlonePolicy()
			p.Read, p.Write = append(p.Read, zip), append(p.Write, work)
			sandbox.Wrap(cmd, self, p)
		}
	}
	return r
}

func TestWhatCodeCanDo(t *testing.T) {
	for name, c := range map[string]struct{ code, want string }{
		"the last line": {"a = 20\na + 22", "42"},
		"a table": {"import csv, statistics\nrows = list(csv.DictReader(open('sales.csv', encoding='utf-8')))\n" +
			"print(sum(float(x['amount']) for x in rows), rows[1]['city'])", "30.5 Zürich"},
		"its own files": {"open('b.txt', 'w').write('hi'); import os; print(sorted(os.listdir()), open('b.txt').read())", "['b.txt', 'reports', 'sales.csv'] hi"},
		"the library":   {"import json, datetime, decimal, re, random, math, fractions, itertools, collections, textwrap, hashlib\nprint(math.comb(50, 6))", "15890700"},
		"in a folder":   {"print(open('reports/june.csv').read())", "7"},
		"no output":     {"a = 1", ""},
		"sys.exit":      {"import sys; print('done'); sys.exit()", "done"},
	} {
		t.Run(name, func(t *testing.T) {
			r := aRunner(t)
			got, err := r.Run(t.Context(), c.code, []Input{{"sales.csv", []byte("city,amount\nWien,10\nZürich,20.5\n")}, {"reports/june.csv", []byte("7")}})
			if err != nil || got != c.want {
				t.Fatalf("%q %v", got, err)
			}
			if left, err := os.ReadDir(r.Folder); err != nil || len(left) != 0 {
				t.Fatal("something is left of the run: ", left, err)
			}
		})
	}
}

// $ is the folder that has the folders of the runs, and a file with a secret.
// Each has to end with an error: one that Python gives when it isn't possible.
func TestWhatCodeCantDo(t *testing.T) {
	for name, c := range map[string]struct{ code, why string }{
		"another file":       {"open('$/secret.txt').read()", "FileNotFoundError"},
		"the folder above":   {"open('../../secret.txt').read()", "Error"},
		"a way out by links": {"import os\nos.symlink('../../secret.txt', 'x')\nopen('x').read()", "Error"},
		"the system":         {"open('/etc/passwd').read()", "FileNotFoundError"},
		"up on Windows":      {"open('..\\..\\secret.txt').read()", "FileNotFoundError"},
		"a program":          {"import subprocess\nsubprocess.run(['/bin/ls'], check=True)", "Error"},
		"a shell":            {"import os\nos.system('ls')", "Error"},
		"the network":        {"import socket\nsocket.create_connection(('127.0.0.1', 80), 2)", "Error"},
		"an address":         {"import urllib.request\nurllib.request.urlopen('http://127.0.0.1/')", "Error"},
		"Python itself":      {"open('/lib/python3.15/json/__init__.py', 'a').write('x')", "Error"},
		"the environment":    {"import os\nos.environ['HOME']", "KeyError: 'HOME'"},
	} {
		// Also without the rights of the system, which not every one has.
		try := func(t *testing.T, alone bool) {
			r := aRunner(t)
			if alone {
				r.Prepare = nil
			}
			folder := filepath.Dir(r.Folder)
			if err := os.WriteFile(filepath.Join(folder, "secret.txt"), []byte("SECRET"), 0o644); err != nil {
				t.Fatal(err)
			}
			got, err := r.Run(t.Context(), strings.ReplaceAll(c.code, "$", filepath.ToSlash(folder)), nil)
			if err == nil || !strings.Contains(got, c.why) || strings.Contains(got, "SECRET") {
				t.Fatalf("%q %v", got, err)
			}
		}
		t.Run(name, func(t *testing.T) { try(t, false) })
		t.Run(name+", alone", func(t *testing.T) { try(t, true) })
	}
}

// What is written counts at once, also while the code has the file open.
func TestAnOpenFileCounts(t *testing.T) {
	work := t.TempDir()
	f, err := os.Create(filepath.Join(work, "a"))
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	if _, err := f.Write(make([]byte, 1000)); err != nil {
		t.Fatal(err)
	}
	if tooMuch(work, 1000) {
		t.Fatal("1000 bytes are allowed")
	}
	if !tooMuch(work, 999) {
		t.Fatal("the open file doesn't count")
	}
}

// Every limit ends the run, and says so.
func TestTheLimits(t *testing.T) {
	for name, c := range map[string]struct{ code, text, why string }{
		"time":          {"print('begun', flush=True)\nwhile True: pass", "begun", "more than 3 seconds"},
		"asleep":        {"import time\ntime.sleep(60)", "Not supported", "failed"},
		"memory":        {"a = bytearray(600_000_000)", "MemoryError", "failed"},
		"one file":      {"f = open('a', 'wb')\nwhile True: f.write(bytes(1_000_000))", "", "64 MB"},
		"many files":    {"n = 0\nwhile True:\n    open(str(n), 'w').close(); n += 1", "", "1000 files"},
		"a lot of text": {"while True: print('x' * 100_000)", "left out", "printed too much"},
		"a mistake":     {"a = 1\nb = a / 0", "line 2: b = a / 0\nZeroDivisionError: division by zero", "failed"},
		"no Python":     {"this is a sentence", "line 1: this is a sentence\nSyntaxError: ", "failed"},
	} {
		t.Run(name, func(t *testing.T) {
			r := aRunner(t)
			if name == "time" { // the others reach their own limit within the product's time, also on a slow disk
				r.Seconds = 3
			}
			got, err := r.Run(t.Context(), c.code, nil)
			if err == nil || !strings.Contains(err.Error(), c.why) || !strings.Contains(got, c.text) || len(got) > maxText+100 {
				t.Fatalf("%q %v", got, err)
			}
		})
	}
	t.Run("nobody waits any more", func(t *testing.T) {
		ctx, stop := context.WithCancel(t.Context())
		time.AfterFunc(300*time.Millisecond, stop)
		if _, err := aRunner(t).Run(ctx, "while True: pass", nil); !errors.Is(err, context.Canceled) {
			t.Fatal(err)
		}
	})
}

func TestOnlyTheRightPython(t *testing.T) {
	r := aRunner(t)
	good := r.Python
	r.Python = filepath.Join(filepath.Dir(good), "gone.zip")
	if _, err := r.Run(t.Context(), "1", nil); !errors.Is(err, ErrMissing) {
		t.Fatal(err)
	}
	other := filepath.Join(t.TempDir(), "python.zip")
	if err := os.WriteFile(other, []byte("something else"), 0o600); err != nil {
		t.Fatal(err)
	}
	r.Python, r.Prepare = other, nil
	if _, err := r.Run(t.Context(), "1", nil); err == nil || !strings.Contains(err.Error(), "install NETTRADES again") {
		t.Fatal(err)
	}
	for _, name := range []string{"../a", "/a", "a/../../b", "a//b", "", ".", ".."} {
		if _, err := r.Run(t.Context(), "1", []Input{{name, nil}}); err == nil {
			t.Error("a file could be called ", name)
		}
	}
}

// The lock file, which the installation is built with, names the same file.
func TestTheSameFileAsInTheInstallation(t *testing.T) {
	b, err := os.ReadFile("../../../launcher/node-runtime.lock.json")
	if err != nil {
		t.Fatal(err)
	}
	var lock struct {
		Python struct{ Version, SHA256 string }
	}
	if err := json.Unmarshal(b, &lock); err != nil || lock.Python.SHA256 != Digest || !strings.HasPrefix(lock.Python.Version, Version+".") {
		t.Fatalf("%+v %v", lock, err)
	}
}
