package main

import (
	"bytes"
	"context"
	"errors"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// The rpc-server of these tests is this program (TestMain): one on a computer
// without a graphics card.
func workerOptions(t *testing.T) options {
	t.Helper()
	t.Setenv("NT_FAKE_RPC", "1")
	o, err := parseRunArgs([]string{"--role", "worker", "--rpc-host", "10.44.0.7", "--rpc-bin", os.Args[0], "--data-dir", t.TempDir()})
	if err != nil {
		t.Fatal(err)
	}
	return o
}

// rpc-server is not started without the firewall rule, and the error says
// exactly what to run (#196).
func TestWorkerDoesNotStartWithoutTheFirewallRule(t *testing.T) {
	o := workerOptions(t)
	o.RPCAllow = "10.44.0.1"
	var asked []string
	old := firewallCheck
	firewallCheck = func(_ context.Context, allow netip.Addr, first, count int) error {
		asked = append(asked, allow.String())
		if first != 50052 || count != 1 {
			t.Errorf("checked ports %d+%d, want 50052+1", first, count)
		}
		return errors.New("rpcfw: no firewall rule for the rpc-server ports")
	}
	defer func() { firewallCheck = old }()

	w, err := startWorkers(context.Background(), o, gpu.Result{}, nil)
	if err == nil {
		w.Stop()
		t.Fatal("rpc-server started without a firewall rule")
	}
	if len(asked) != 1 || asked[0] != "10.44.0.1" {
		t.Fatalf("firewall checked for %v", asked)
	}
	if !strings.Contains(err.Error(), "firewall apply --allow 10.44.0.1 --rpc-port 50052") {
		t.Fatalf("the error should give the command to run: %v", err)
	}
}

// Over the internet a worker is reached through WireGuard: it listens on,
// and admits, private addresses only.
func TestWorkerRefusesAddressesThatAreNotPrivate(t *testing.T) {
	old := firewallCheck
	firewallCheck = func(context.Context, netip.Addr, int, int) error { return nil }
	defer func() { firewallCheck = old }()

	o := workerOptions(t)
	o.RPCHost, o.RPCAllow = "203.0.113.5", "10.44.0.1"
	if _, err := startWorkers(context.Background(), o, gpu.Result{}, nil); err == nil || !strings.Contains(err.Error(), "WireGuard") {
		t.Fatalf("public listen address: %v", err)
	}
	o = workerOptions(t)
	o.RPCAllow = "198.51.100.1"
	if _, err := startWorkers(context.Background(), o, gpu.Result{}, nil); err == nil || !strings.Contains(err.Error(), "WireGuard") {
		t.Fatalf("public Coordinator address: %v", err)
	}
}

// Without --rpc-allow the Coordinator's address comes from the enrolment.
func TestWorkerAllowComesFromTheEnrolment(t *testing.T) {
	o := workerOptions(t)
	if _, err := workerAllow(o); err == nil || !strings.Contains(err.Error(), "--rpc-allow") {
		t.Fatalf("not enrolled: %v", err)
	}
	e := coordlink.Enrolment{CoordinatorURL: "http://127.0.0.1:8000", NodeKey: "nd-0123456789abcdef", Audience: coordlink.Audience,
		HeartbeatTokenSeconds: 60, EnrolledAt: time.Now().UTC()}
	if err := coordlink.SaveEnrolment(filepath.Join(o.DataDir, enrolmentFile), e); err != nil {
		t.Fatal(err)
	}
	a, err := workerAllow(o)
	if err != nil || a.String() != "127.0.0.1" {
		t.Fatalf("from enrolment: %v %v", a, err)
	}
	o.RPCAllow = "10.44.0.1"
	if a, err := workerAllow(o); err != nil || a.String() != "10.44.0.1" {
		t.Fatalf("--rpc-allow wins: %v %v", a, err)
	}
	o.RPCAllow = "coordinator.example"
	if _, err := workerAllow(o); err == nil {
		t.Fatal("a host name was accepted")
	}
}

func TestFirewallShowPrintsTheRuleWithoutRoot(t *testing.T) {
	var out bytes.Buffer
	if code := firewallCmd([]string{"show", "--allow", "10.44.0.1"}, &out); code != 0 {
		t.Fatalf("exit %d", code)
	}
	if !strings.Contains(out.String(), "tcp dport 50052-50059 ip saddr 10.44.0.1 accept") {
		t.Fatalf("show printed:\n%s", out.String())
	}
	for _, bad := range [][]string{
		{"show"},                             // no address
		{"show", "--allow", "8.8.8.8"},       // not private
		{"show", "--allow", "10.0.0.1", "x"}, // stray argument
		{"bogus"},
		{},
	} {
		if code := firewallCmd(bad, &out); code == 0 {
			t.Errorf("%v accepted", bad)
		}
	}
}

func TestFirewallApplyAndRemoveNeedRoot(t *testing.T) {
	old := isRoot
	isRoot = func() bool { return false }
	defer func() { isRoot = old }()
	for _, args := range [][]string{{"apply", "--allow", "10.44.0.1"}, {"remove"}} {
		var out bytes.Buffer
		if code := firewallCmd(args, &out); code == 0 {
			t.Errorf("%v worked without root", args)
		}
	}
}
