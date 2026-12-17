//go:build !windows

// These tests check Unix file owners and permission bits, which Windows
// doesn't have. Collect reads them only when the computer runs Linux.

package selling

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

// runFunc is a gpu.Runner made from a function.
type runFunc func(name string, args ...string) ([]byte, error)

func (f runFunc) Run(_ context.Context, name string, args ...string) ([]byte, error) {
	return f(name, args...)
}

func rootOwner(os.FileInfo) (uint32, bool) { return 0, true }

// testEnv returns a Linux Env with a trusted runsc in its own directory, a
// TPM 2.0 with a boot measurement log, and a runsc that lists one driver.
func testEnv(t *testing.T) (Env, string) {
	t.Helper()
	dir := t.TempDir()
	bin := filepath.Join(dir, "runsc")
	if err := os.WriteFile(bin, []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	writeTPM(t, root, "2", true)
	env := Env{
		OS:        "linux",
		RunscDirs: []string{filepath.Join(dir, "not-here"), dir},
		SysRoot:   root,
		Owner:     rootOwner,
		Run: runFunc(func(name string, args ...string) ([]byte, error) {
			if name != bin || !reflect.DeepEqual(args, []string{"nvproxy", "list-supported-drivers"}) {
				return nil, errors.New("unexpected command: " + name + " " + strings.Join(args, " "))
			}
			return []byte("570.172.08\n"), nil
		}),
	}
	return env, bin
}

func writeTPM(t *testing.T, root, major string, log bool) {
	t.Helper()
	if major != "" {
		p := filepath.Join(root, "sys/class/tpm/tpm0/tpm_version_major")
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(major+"\n"), 0o444); err != nil {
			t.Fatal(err)
		}
	}
	if log {
		p := filepath.Join(root, "sys/kernel/security/tpm0/binary_bios_measurements")
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte{0}, 0o440); err != nil {
			t.Fatal(err)
		}
	}
}

func withH100() gpu.Result { return gpu.Result{GPUs: []gpu.Info{h100("570.172.08")}} }

func TestCollectOnATrustedComputer(t *testing.T) {
	env, bin := testEnv(t)
	f := Collect(context.Background(), env, withH100(), true)
	want := Runsc{Path: bin, SupportedDrivers: []string{"570.172.08"}}
	if !reflect.DeepEqual(f.Runsc, want) {
		t.Fatalf("runsc: got %+v, want %+v", f.Runsc, want)
	}
	if f.TPM != (TPM{Version2: true, MeasuredBootLog: true}) {
		t.Fatalf("tpm: got %+v", f.TPM)
	}
	wantCodes(t, Decide(f, testedH100))
}

func TestCollectReadsNothingWhenNotLinux(t *testing.T) {
	env, _ := testEnv(t)
	env.OS = "windows"
	env.Run = runFunc(func(string, ...string) ([]byte, error) {
		t.Fatal("runsc must not be run when the computer isn't Linux")
		return nil, nil
	})
	f := Collect(context.Background(), env, withH100(), true)
	if !reflect.DeepEqual(f.Runsc, Runsc{}) || f.TPM != (TPM{}) {
		t.Fatalf("nothing should be read: %+v", f)
	}
	wantCodes(t, Decide(f, testedH100), ReasonNotLinux)
}

func TestCollectRunscNotFound(t *testing.T) {
	env, _ := testEnv(t)
	env.RunscDirs = []string{t.TempDir()}
	f := Collect(context.Background(), env, gpu.Result{}, true)
	if f.Runsc.Path != "" {
		t.Fatalf("runsc should not be found: %+v", f.Runsc)
	}
}

func TestCollectUntrustedRunsc(t *testing.T) {
	cases := map[string]func(t *testing.T, env *Env, bin string){
		"not owned by root": func(t *testing.T, env *Env, bin string) {
			env.Owner = func(os.FileInfo) (uint32, bool) { return 1000, true }
		},
		"owner unknown": func(t *testing.T, env *Env, bin string) {
			env.Owner = func(os.FileInfo) (uint32, bool) { return 0, false }
		},
		"writable by others": func(t *testing.T, env *Env, bin string) {
			if err := os.Chmod(bin, 0o757); err != nil {
				t.Fatal(err)
			}
		},
		"writable by the group": func(t *testing.T, env *Env, bin string) {
			if err := os.Chmod(bin, 0o775); err != nil {
				t.Fatal(err)
			}
		},
		"not executable": func(t *testing.T, env *Env, bin string) {
			if err := os.Chmod(bin, 0o644); err != nil {
				t.Fatal(err)
			}
		},
		"directory writable by others": func(t *testing.T, env *Env, bin string) {
			if err := os.Chmod(filepath.Dir(bin), 0o777); err != nil {
				t.Fatal(err)
			}
		},
		"a symbolic link": func(t *testing.T, env *Env, bin string) {
			target := filepath.Join(t.TempDir(), "real-runsc")
			if err := os.Rename(bin, target); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(target, bin); err != nil {
				t.Fatal(err)
			}
		},
	}
	for name, change := range cases {
		t.Run(name, func(t *testing.T) {
			env, bin := testEnv(t)
			env.Run = runFunc(func(string, ...string) ([]byte, error) {
				t.Fatal("an untrusted runsc must not be run")
				return nil, nil
			})
			change(t, &env, bin)
			f := Collect(context.Background(), env, withH100(), true)
			if f.Runsc.Path != bin || f.Runsc.Untrusted == "" {
				t.Fatalf("runsc should be found and untrusted: %+v", f.Runsc)
			}
			wantCodes(t, Decide(f, testedH100), ReasonRunscUntrusted)
		})
	}
}

func TestCollectSkipsTheDriverListWithoutNVIDIA(t *testing.T) {
	env, _ := testEnv(t)
	env.Run = runFunc(func(string, ...string) ([]byte, error) {
		t.Fatal("runsc's driver list is only needed for NVIDIA GPUs")
		return nil, nil
	})
	f := Collect(context.Background(), env, gpu.Result{}, true)
	if f.Runsc.SupportedDrivers != nil || f.Runsc.DriversErr != "" {
		t.Fatalf("got %+v", f.Runsc)
	}
	wantCodes(t, Decide(f, nil))
}

func TestCollectDriverListFailures(t *testing.T) {
	outputs := map[string]runFunc{
		"runsc fails": func(string, ...string) ([]byte, error) {
			return nil, errors.New("exit status 1")
		},
		"no versions listed": func(string, ...string) ([]byte, error) {
			return []byte("nvproxy is not linked into this binary\n"), nil
		},
	}
	for name, run := range outputs {
		t.Run(name, func(t *testing.T) {
			env, _ := testEnv(t)
			env.Run = run
			f := Collect(context.Background(), env, withH100(), true)
			if f.Runsc.DriversErr == "" {
				t.Fatalf("the failure must be recorded: %+v", f.Runsc)
			}
			wantCodes(t, Decide(f, testedH100), ReasonRunscDriversUnreadable)
		})
	}
}

func TestCollectTPM(t *testing.T) {
	cases := []struct {
		name  string
		major string
		log   bool
		want  TPM
	}{
		{"no TPM", "", false, TPM{}},
		{"TPM 1.2", "1", true, TPM{}},
		{"TPM 2.0 without a boot log", "2", false, TPM{Version2: true}},
		{"TPM 2.0 with a boot log", "2", true, TPM{Version2: true, MeasuredBootLog: true}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			env, _ := testEnv(t)
			env.SysRoot = t.TempDir()
			writeTPM(t, env.SysRoot, c.major, c.log)
			if got := Collect(context.Background(), env, gpu.Result{}, true).TPM; got != c.want {
				t.Fatalf("got %+v, want %+v", got, c.want)
			}
		})
	}
}
