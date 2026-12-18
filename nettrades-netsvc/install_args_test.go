package main

import (
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"testing"
)

// `install` writes its flags into the service's command line. A mistake must
// be refused when the service is installed, not show up later as a service
// that restarts every five seconds.
func TestInstallRunArgsRefusesMistakesAtInstallTime(t *testing.T) {
	never := func(string) bool { return false }
	for name, args := range map[string][]string{
		"unknown flag":          {"--rcp-host", "10.0.0.2"},
		"worker without host":   {"--role", "worker"},
		"unknown role":          {"--role", "hub"},
		"every interface":       {"--role", "worker", "--rpc-host", "0.0.0.0"},
		"every interface (v6)":  {"--role", "worker", "--rpc-host", "::"},
		"host name, not an IP":  {"--role", "worker", "--rpc-host", "gpu1.example"},
		"stray argument":        {"--role", "worker", "--rpc-host", "10.0.0.2", "extra"},
		"exit with parent":      {"--exit-with-parent"},
		"windows service flag":  {"--service"},
		"port out of range":     {"--role", "worker", "--rpc-host", "10.0.0.2", "--rpc-port", "80"},
		"rpc flags on a node":   {"--rpc-host", "10.0.0.2"},
		"rpc account on a node": {"--rpc-account", "someone"},
		"rpc allow on a node":   {"--rpc-allow", "10.44.0.1"},
	} {
		if _, err := installRunArgs("/opt/bin", args, never); err == nil {
			t.Errorf("%s: %v was accepted", name, args)
		}
	}
}

// A worker installed from the bundle runs the bundled rpc-server, the same
// way the node runs the bundled llama-server, not whatever is first on PATH.
func TestInstallRunArgsPinsTheBundledRPCServer(t *testing.T) {
	bin := "/opt/nettrades/bin"
	// rpc-server.exe on Windows, as the bundle names it there.
	name := "rpc-server"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	has := func(p string) bool { return p == filepath.Join(bin, name) }
	got, err := installRunArgs(bin, []string{"--role", "worker", "--rpc-host", "10.0.0.2"}, has)
	if err != nil {
		t.Fatal(err)
	}
	want := []string{"--role", "worker", "--rpc-host", "10.0.0.2", "--rpc-bin", filepath.Join(bin, name)}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("got %v, want %v", got, want)
	}

	// An explicit --rpc-bin is kept as given.
	explicit := []string{"--role", "worker", "--rpc-host", "10.0.0.2", "--rpc-bin", "/usr/local/bin/rpc-server"}
	got, err = installRunArgs(bin, explicit, has)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got, explicit) {
		t.Errorf("explicit --rpc-bin changed: %v", got)
	}

	// A node gets no rpc-server flags at all.
	got, err = installRunArgs(bin, []string{"--addr", "127.0.0.1:1"}, has)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(strings.Join(got, " "), "rpc") {
		t.Errorf("node install got rpc flags: %v", got)
	}
}

// Without a bundled rpc-server and without --rpc-bin the install is refused:
// the service would otherwise look for rpc-server on PATH at every start.
func TestInstallRunArgsNeedsAnRPCServerForAWorker(t *testing.T) {
	never := func(string) bool { return false }
	_, err := installRunArgs("/opt/bin", []string{"--role", "worker", "--rpc-host", "10.0.0.2"}, never)
	if err == nil || !strings.Contains(err.Error(), "rpc-server") {
		t.Fatalf("want an error naming rpc-server, got %v", err)
	}
}

// #196: over the internet a worker is reached through WireGuard, so it
// listens on, and admits, private addresses only. Refused at install time,
// for that reason (not some other).
func TestInstallRunArgsRefusesAWorkerOutsidePrivateNetworks(t *testing.T) {
	has := func(string) bool { return true }
	for name, c := range map[string]struct {
		args []string
		why  string
	}{
		"public listen address":      {[]string{"--role", "worker", "--rpc-host", "203.0.113.5"}, "WireGuard"},
		"public Coordinator address": {[]string{"--role", "worker", "--rpc-host", "10.0.0.2", "--rpc-allow", "198.51.100.1"}, "WireGuard"},
		"Coordinator by name":        {[]string{"--role", "worker", "--rpc-host", "10.0.0.2", "--rpc-allow", "coordinator.example"}, "IP address"},
	} {
		_, err := installRunArgs("/opt/bin", c.args, has)
		if err == nil || !strings.Contains(err.Error(), c.why) {
			t.Errorf("%s: want an error about %q, got %v", name, c.why, err)
		}
	}
	if _, err := installRunArgs("/opt/bin", []string{"--role", "worker", "--rpc-host", "10.0.0.2", "--rpc-allow", "10.0.0.1"}, has); err != nil {
		t.Errorf("a private worker was refused: %v", err)
	}
}
