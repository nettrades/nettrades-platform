//go:build !windows

package main

import (
	"context"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/install"
)

// install must copy the running bundle to the stable per-user location and
// point the unit at that copy, never at the Launcher's (AppImage/updater)
// directory.
func TestStableInstallCopiesBundleAndPointsUnitAtCopy(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_DATA_HOME", "")
	self, _ := os.Executable()
	self, _ = filepath.EvalSymlinks(self)
	// Simulate a bundled llama-server next to the daemon.
	ls := filepath.Join(filepath.Dir(self), "llama-server")
	if err := os.WriteFile(ls, []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	defer os.Remove(ls)

	exe, args, err := stableInstall([]string{"--addr", "127.0.0.1:1"})
	if err != nil {
		t.Fatal(err)
	}
	bin, _ := install.BinDir(runtime.GOOS, home, "", "")
	if !strings.HasPrefix(exe, bin+string(filepath.Separator)) {
		t.Errorf("unit must run the stable copy %s, got %s", bin, exe)
	}
	if fi, err := os.Stat(exe); err != nil || fi.Mode().Perm()&0o100 == 0 {
		t.Errorf("stable executable missing or not executable: %v", err)
	}
	want := []string{"run", "--server-bin", filepath.Join(bin, "llama-server"), "--addr", "127.0.0.1:1"}
	if strings.Join(args, "|") != strings.Join(want, "|") {
		t.Errorf("args = %v\nwant   %v", args, want)
	}
	if v := install.InstalledVersion(bin); v != Version {
		t.Errorf("VERSION = %q want %q", v, Version)
	}
}

// Unix only: on Windows checkTokenFile verifies the owner SID instead
// (token_acl_windows.go), which a test process cannot satisfy.
func TestTokenFileWithLooseModeRefused(t *testing.T) {
	dir := t.TempDir()
	p := filepath.Join(dir, "tok")
	os.WriteFile(p, []byte(strings.Repeat("a", 64)), 0o644)
	err := runDaemon(context.Background(), options{
		Addr: "127.0.0.1:0", DataDir: dir, TokenFile: p,
		Providers: []gpu.Provider{fakeGPU{}}, Logf: t.Logf, Stdout: io.Discard,
	})
	if err == nil || !strings.Contains(err.Error(), "0600") {
		t.Fatalf("a world-readable token file must be refused, got %v", err)
	}
}

// A worker's unit runs the stable copy of the bundled rpc-server, never the
// copy in the Launcher's directory, which the Launcher's updater replaces.
func TestStableInstallPointsWorkerAtStableRPCServer(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_DATA_HOME", "")
	self, _ := os.Executable()
	self, _ = filepath.EvalSymlinks(self)
	rpc := filepath.Join(filepath.Dir(self), "rpc-server")
	if err := os.WriteFile(rpc, []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	defer os.Remove(rpc)

	_, args, err := stableInstall([]string{"--role", "worker", "--rpc-host", "10.0.0.2"})
	if err != nil {
		t.Fatal(err)
	}
	bin, _ := install.BinDir(runtime.GOOS, home, "", "")
	line := strings.Join(args, " ")
	if !strings.Contains(line, "--rpc-bin "+filepath.Join(bin, "rpc-server")) {
		t.Errorf("unit must run the stable rpc-server in %s: %s", bin, line)
	}
	if _, _, err := stableInstall([]string{"--role", "worker", "--rpc-host", "0.0.0.0"}); err == nil {
		t.Error("a worker on every interface was installed")
	}
}

// #673: a person at a terminal types "nettrades-node". The link is made for
// the installed copy, and only that link is ever removed.
func TestTheCommandIsALinkToTheInstalledCopy(t *testing.T) {
	home := t.TempDir()
	t.Setenv("XDG_DATA_HOME", "")
	bin, err := install.BinDir(runtime.GOOS, home, "", "")
	if err != nil {
		t.Fatal(err)
	}
	link, exe := commandLink(home), filepath.Join(bin, "nettrades-node")
	for range 2 { // an update makes it again
		linkCommand(home, exe)
		if to, err := os.Readlink(link); err != nil || to != exe {
			t.Fatalf("the link goes to %q: %v", to, err)
		}
	}
	unlinkCommand(home)
	if _, err := os.Lstat(link); !os.IsNotExist(err) {
		t.Errorf("the link is still there: %v", err)
	}

	if err := os.Symlink("/usr/bin/true", link); err != nil {
		t.Fatal(err)
	}
	unlinkCommand(home)
	if _, err := os.Lstat(link); err != nil {
		t.Errorf("a link to another program was removed: %v", err)
	}
	_ = os.Remove(link)
	if err := os.WriteFile(link, []byte("mine"), 0o755); err != nil {
		t.Fatal(err)
	}
	linkCommand(home, exe)
	unlinkCommand(home)
	if b, err := os.ReadFile(link); err != nil || string(b) != "mine" {
		t.Errorf("a program of the person was replaced: %q, %v", b, err)
	}
}
