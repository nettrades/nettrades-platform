//go:build linux

package main

import (
	"bytes"
	"context"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/rpcfw"
)

// fakeSystem points the firewall commands at a temporary directory, with
// fake nft and systemctl that record what they were asked, in order.
func fakeSystem(t *testing.T, root bool, active map[string]bool) *[]string {
	t.Helper()
	dir := t.TempDir()
	calls := &[]string{}
	saved := []any{isRoot, firewallRuleFile, firewallUnitPath, firewallKeepServicePath, firewallKeepTimerPath, nftRun, lookNft, systemctl}
	t.Cleanup(func() {
		isRoot = saved[0].(func() bool)
		firewallRuleFile, firewallUnitPath = saved[1].(string), saved[2].(string)
		firewallKeepServicePath, firewallKeepTimerPath = saved[3].(string), saved[4].(string)
		nftRun = saved[5].(rpcfw.Runner)
		lookNft = saved[6].(func() (string, error))
		systemctl = saved[7].(func(context.Context, ...string) ([]byte, error))
	})
	isRoot = func() bool { return root }
	firewallRuleFile = filepath.Join(dir, "etc", "rpc-firewall.nft")
	firewallUnitPath = filepath.Join(dir, firewallUnit)
	firewallKeepServicePath = filepath.Join(dir, firewallKeepService)
	firewallKeepTimerPath = filepath.Join(dir, firewallKeepTimer)
	nftRun = func(_ context.Context, args []string, _ string) (string, error) {
		*calls = append(*calls, "nft "+strings.Join(args, " "))
		return "", nil
	}
	lookNft = func() (string, error) { return "/usr/sbin/nft", nil }
	systemctl = func(_ context.Context, args ...string) ([]byte, error) {
		*calls = append(*calls, "systemctl "+strings.Join(args, " "))
		if args[0] == "is-active" && !active[args[len(args)-1]] {
			return nil, os.ErrNotExist
		}
		return nil, nil
	}
	return calls
}

func indexOf(calls []string, prefix string) int {
	for i, c := range calls {
		if strings.HasPrefix(c, prefix) {
			return i
		}
	}
	return -1
}

// apply --persist installs and starts the keep timer with the boot unit;
// remove stops the timer before it removes the rule (#233).
func TestFirewallPersistInstallsTheKeepTimerAndRemoveStopsItFirst(t *testing.T) {
	calls := fakeSystem(t, true, nil)
	var out bytes.Buffer
	if code := firewallCmd([]string{"apply", "--allow", "10.44.0.1", "--persist"}, &out); code != 0 {
		t.Fatalf("apply exit %d: %s %v", code, out.String(), *calls)
	}
	for _, p := range []string{firewallRuleFile, firewallUnitPath, firewallKeepServicePath, firewallKeepTimerPath} {
		if _, err := os.Stat(p); err != nil {
			t.Errorf("not written: %v", err)
		}
	}
	svc, _ := os.ReadFile(firewallKeepServicePath)
	if !strings.Contains(string(svc), "ExecStart=/usr/sbin/nft -f "+firewallRuleFile) {
		t.Errorf("keep service:\n%s", svc)
	}
	if indexOf(*calls, "systemctl enable --now "+firewallKeepTimer) < 0 {
		t.Errorf("keep timer not enabled: %v", *calls)
	}

	*calls = nil
	if code := firewallCmd([]string{"remove"}, &out); code != 0 {
		t.Fatalf("remove exit %d: %v", code, *calls)
	}
	stop, del := indexOf(*calls, "systemctl disable --now "+firewallKeepTimer), indexOf(*calls, "nft delete table")
	if stop < 0 || del < 0 || stop > del {
		t.Fatalf("the timer must stop before the rule goes: %v", *calls)
	}
	for _, p := range []string{firewallRuleFile, firewallUnitPath, firewallKeepServicePath, firewallKeepTimerPath} {
		if _, err := os.Stat(p); err == nil {
			t.Errorf("left behind: %s", p)
		}
	}
}

// Without root the worker relies on the saved rule, the boot unit and the
// keep timer; without the timer it does not start rpc-server (#233).
func TestNonRootWorkerNeedsTheKeepTimer(t *testing.T) {
	allow := netip.MustParseAddr("10.44.0.1")
	active := map[string]bool{firewallUnit: true}
	fakeSystem(t, false, active)
	script, _ := rpcfw.Ruleset(rpcfw.Rule{Allow: allow, FirstPort: 50052, Count: rpcfw.DefaultCount})
	_ = os.MkdirAll(filepath.Dir(firewallRuleFile), 0o755)
	if err := os.WriteFile(firewallRuleFile, []byte(script), 0o644); err != nil {
		t.Fatal(err)
	}
	err := checkWorkerFirewall(context.Background(), allow, 50052, 1)
	if err == nil || !strings.Contains(err.Error(), firewallKeepTimer) {
		t.Fatalf("started without the keep timer: %v", err)
	}
	active[firewallKeepTimer] = true
	if err := checkWorkerFirewall(context.Background(), allow, 50052, 1); err != nil {
		t.Fatal(err)
	}
}

// As root, the reload uses the saved rule when it is valid, and otherwise
// loads the rule for the worker's ports.
func TestReloadWorkerFirewall(t *testing.T) {
	allow := netip.MustParseAddr("10.44.0.1")
	calls := fakeSystem(t, true, nil)
	if err := reloadWorkerFirewall(context.Background(), allow, 50052, 2); err != nil {
		t.Fatal(err)
	}
	if len(*calls) != 1 || (*calls)[0] != "nft -f -" {
		t.Fatalf("without a saved rule: %v", *calls)
	}
	script, _ := rpcfw.Ruleset(rpcfw.Rule{Allow: allow, FirstPort: 50052, Count: rpcfw.DefaultCount})
	_ = os.MkdirAll(filepath.Dir(firewallRuleFile), 0o755)
	_ = os.WriteFile(firewallRuleFile, []byte(script), 0o644)
	*calls = nil
	if err := reloadWorkerFirewall(context.Background(), allow, 50052, 2); err != nil {
		t.Fatal(err)
	}
	if len(*calls) != 1 || (*calls)[0] != "nft -f "+firewallRuleFile {
		t.Fatalf("with a saved rule: %v", *calls)
	}
}
