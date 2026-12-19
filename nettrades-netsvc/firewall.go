package main

// =============================================================================
// firewall.go — the GPU worker's firewall rule (#196, internal/rpcfw)
// =============================================================================
//   nettrades-netsvc firewall show   --allow IP [--rpc-port P] [--count N]
//   nettrades-netsvc firewall apply  --allow IP [--rpc-port P] [--count N] [--persist]
//   nettrades-netsvc firewall remove
//
// show prints the nftables rule (no root needed), for an administrator who
// manages the firewall another way. apply loads it (root); --persist also
// saves it to /etc/nettrades/rpc-firewall.nft with a systemd unit that
// loads it at boot and a timer that loads it again every minute (#233).
// remove takes all of that away, stopping the timer first.
//
// The worker (--role worker) checks the rule before it starts rpc-server
// and does not start it without one (startWorkers), then again every 30
// seconds while rpc-server runs (firewall_guard.go). As root it checks the
// live table; otherwise, since listing nftables needs root, it checks the
// saved rule file and that the boot unit and the timer are active.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/netip"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/rpcfw"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/worker"
)

const (
	firewallUnit        = "nettrades-rpc-firewall.service"
	firewallKeepService = "nettrades-rpc-firewall-keep.service"
	firewallKeepTimer   = "nettrades-rpc-firewall-keep.timer"
)

// Where the rule and the units are saved, and how nft and systemctl are
// run. Variables so the tests can use a temporary directory and fakes.
var (
	firewallRuleFile        = "/etc/nettrades/rpc-firewall.nft"
	firewallUnitPath        = "/etc/systemd/system/" + firewallUnit
	firewallKeepServicePath = "/etc/systemd/system/" + firewallKeepService
	firewallKeepTimerPath   = "/etc/systemd/system/" + firewallKeepTimer

	nftRun  rpcfw.Runner = rpcfw.Nft
	lookNft              = func() (string, error) { return exec.LookPath("nft") }
	// systemctl runs systemctl with args and returns its combined output.
	systemctl = func(ctx context.Context, args ...string) ([]byte, error) {
		return exec.CommandContext(ctx, "systemctl", args...).CombinedOutput()
	}
)

// unitActive reports whether a systemd unit is active.
func unitActive(ctx context.Context, unit string) bool {
	_, err := systemctl(ctx, "is-active", "--quiet", unit)
	return err == nil
}

// isRoot reports whether this process may change the firewall. A variable
// so tests can check the refusal without being root.
var isRoot = func() bool { return runtime.GOOS != "windows" && os.Geteuid() == 0 }

// checkWorkerNetwork is what startWorkers checks before it starts
// rpc-server (#196). rpc-server has no authentication, so it starts only
// when all of these hold:
//   - it listens on a private (LAN or WireGuard) address, --rpc-host;
//   - the Coordinator it admits, workerAllow, is a private address too;
//   - the firewall rule admits that Coordinator alone on the workers'
//     ports, firewallCheck.
//
// The error for a missing rule ends with the command that adds it.
func checkWorkerNetwork(ctx context.Context, o options, workers int) error {
	host, err := netip.ParseAddr(o.RPCHost)
	if err != nil {
		return err
	}
	if err := rpcfw.CheckPrivate("rpc-server", host); err != nil {
		return err
	}
	allow, err := workerAllow(o)
	if err != nil {
		return err
	}
	if err := rpcfw.CheckPrivate("Coordinator", allow); err != nil {
		return err
	}
	if err := firewallCheck(ctx, allow, o.RPCPort, workers); err != nil {
		return fmt.Errorf("%w\nrpc-server is not started without it. As root, run:\n  nettrades-netsvc firewall apply --allow %s --rpc-port %d --persist",
			err, allow, o.RPCPort)
	}
	return nil
}

// firewallCheck checks the rule before rpc-server starts. A variable so the
// worker's tests need neither root nor nftables.
var firewallCheck = checkWorkerFirewall

func checkWorkerFirewall(ctx context.Context, allow netip.Addr, first, count int) error {
	if runtime.GOOS != "linux" {
		return fmt.Errorf("the GPU worker's firewall rule is implemented on Linux only")
	}
	if isRoot() {
		return rpcfw.Verify(ctx, nftRun, allow, first, count)
	}
	saved, err := os.ReadFile(firewallRuleFile)
	if err != nil {
		return fmt.Errorf("rpcfw: no saved firewall rule (%v)", err)
	}
	if err := rpcfw.VerifyText(string(saved), allow, first, count); err != nil {
		return err
	}
	if !unitActive(ctx, firewallUnit) {
		return fmt.Errorf("rpcfw: %s is not active, so the saved rule is not loaded", firewallUnit)
	}
	if !unitActive(ctx, firewallKeepTimer) {
		return fmt.Errorf("rpcfw: %s is not active, so nothing loads the rule again if it is removed", firewallKeepTimer)
	}
	return nil
}

// firewallReload puts the rule back while rpc-server runs (root only). A
// variable so the daemon's tests need neither root nor nftables.
var firewallReload = reloadWorkerFirewall

// reloadWorkerFirewall loads the saved rule again when it is valid for
// allow and the worker's ports, and otherwise loads the rule for them.
func reloadWorkerFirewall(ctx context.Context, allow netip.Addr, first, count int) error {
	if saved, err := os.ReadFile(firewallRuleFile); err == nil && rpcfw.VerifyText(string(saved), allow, first, count) == nil {
		if _, err := nftRun(ctx, []string{"-f", firewallRuleFile}, ""); err != nil {
			return fmt.Errorf("rpcfw: nft: %w", err)
		}
		return nil
	}
	return rpcfw.Apply(ctx, nftRun, rpcfw.Rule{Allow: allow, FirstPort: first, Count: max(count, rpcfw.DefaultCount)})
}

// workerAllow is the address rpc-server admits: --rpc-allow, or the
// Coordinator's address from the enrolment when that is an IP address.
func workerAllow(o options) (netip.Addr, error) {
	if o.RPCAllow != "" {
		a, err := netip.ParseAddr(o.RPCAllow)
		if err != nil {
			return netip.Addr{}, fmt.Errorf("--rpc-allow %q must be the Coordinator's IP address", o.RPCAllow)
		}
		return a, nil
	}
	e, err := coordlink.LoadEnrolment(filepath.Join(o.DataDir, enrolmentFile))
	if err != nil {
		return netip.Addr{}, fmt.Errorf("enrol with the Coordinator first, or give its address with --rpc-allow (%v)", err)
	}
	u, _ := url.Parse(e.CoordinatorURL)
	a, err := netip.ParseAddr(u.Hostname())
	if err != nil {
		return netip.Addr{}, fmt.Errorf("the Coordinator is enrolled by name (%s); give its IP address with --rpc-allow", u.Hostname())
	}
	return a, nil
}

func firewallCmd(args []string, stdout io.Writer) int {
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "firewall: show | apply | remove")
		return 2
	}
	sub := args[0]
	fs := flag.NewFlagSet("firewall "+sub, flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	allow := fs.String("allow", "", "the Coordinator's IP address (LAN or WireGuard)")
	port := fs.Int("rpc-port", worker.DefaultBasePort, "the first rpc-server port")
	count := fs.Int("count", rpcfw.DefaultCount, "ports covered from --rpc-port (one per GPU)")
	persist := fs.Bool("persist", false, "apply: also load the rule at every boot")
	if err := fs.Parse(args[1:]); err != nil || fs.NArg() != 0 {
		fmt.Fprintln(os.Stderr, "firewall: bad arguments:", err, fs.Args())
		return 2
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	switch sub {
	case "show", "apply":
		a, err := netip.ParseAddr(*allow)
		if err != nil {
			fmt.Fprintln(os.Stderr, "firewall: --allow must be the Coordinator's IP address")
			return 2
		}
		r := rpcfw.Rule{Allow: a, FirstPort: *port, Count: *count}
		script, err := rpcfw.Ruleset(r)
		if err != nil {
			fmt.Fprintln(os.Stderr, "firewall:", err)
			return 2
		}
		if sub == "show" {
			fmt.Fprint(stdout, script)
			return 0
		}
		if err := firewallApply(ctx, r, script, *persist); err != nil {
			fmt.Fprintln(os.Stderr, "firewall:", err)
			return 1
		}
		fmt.Fprintf(stdout, "rpc-server ports %d-%d admit only %s\n", *port, *port+*count-1, a)
		return 0
	case "remove":
		if err := firewallRemove(ctx); err != nil {
			fmt.Fprintln(os.Stderr, "firewall:", err)
			return 1
		}
		fmt.Fprintln(stdout, "firewall rule removed")
		return 0
	default:
		fmt.Fprintf(os.Stderr, "firewall: unknown command %q (show | apply | remove)\n", sub)
		return 2
	}
}

func firewallApply(ctx context.Context, r rpcfw.Rule, script string, persist bool) error {
	if runtime.GOOS != "linux" {
		return errors.New("implemented on Linux only")
	}
	if !isRoot() {
		return errors.New("changing the firewall needs root: run it with sudo")
	}
	if err := rpcfw.Apply(ctx, nftRun, r); err != nil {
		return err
	}
	if !persist {
		return nil
	}
	nft, err := lookNft()
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(firewallRuleFile), 0o755); err != nil {
		return err
	}
	if err := writeFileAtomic(firewallRuleFile, []byte(script), 0o644); err != nil {
		return err
	}
	units := []struct{ path, text string }{
		{firewallUnitPath, rpcfw.BootUnit(nft, firewallRuleFile)},
		{firewallKeepServicePath, rpcfw.KeepService(nft, firewallRuleFile)},
		{firewallKeepTimerPath, rpcfw.KeepTimer(firewallKeepService)},
	}
	for _, u := range units {
		if err := writeFileAtomic(u.path, []byte(u.text), 0o644); err != nil {
			return err
		}
	}
	for _, a := range [][]string{
		{"daemon-reload"},
		{"enable", firewallUnit}, {"restart", firewallUnit},
		{"enable", "--now", firewallKeepTimer},
	} {
		if out, err := systemctl(ctx, a...); err != nil {
			return fmt.Errorf("systemctl %v: %v: %s", a, err, out)
		}
	}
	return nil
}

func firewallRemove(ctx context.Context) error {
	if runtime.GOOS != "linux" {
		return errors.New("implemented on Linux only")
	}
	if !isRoot() {
		return errors.New("changing the firewall needs root: run it with sudo")
	}
	// The timer goes first: otherwise it could load the rule again after
	// it has been removed.
	reload := false
	for _, u := range []struct{ name, path string }{
		{firewallKeepTimer, firewallKeepTimerPath},
		{firewallKeepService, firewallKeepServicePath},
		{firewallUnit, firewallUnitPath},
	} {
		if _, err := os.Stat(u.path); err != nil {
			continue
		}
		_, _ = systemctl(ctx, "disable", "--now", u.name)
		if err := os.Remove(u.path); err != nil {
			return err
		}
		reload = true
	}
	if reload {
		_, _ = systemctl(ctx, "daemon-reload")
	}
	if err := os.Remove(firewallRuleFile); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	return rpcfw.Remove(ctx, nftRun)
}

// writeFileAtomic writes via a temporary file in the same directory.
func writeFileAtomic(path string, b []byte, mode os.FileMode) error {
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, b, mode); err != nil {
		return err
	}
	if err := os.Chmod(tmp, mode); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}
