// =============================================================================
// FILE: nettrades-netsvc/internal/rpcfw/rpcfw.go
// PURPOSE:
//
//	The firewall rule for a GPU worker's rpc-server ports (issue #196).
//
//	llama.cpp's rpc-server has no authentication: anyone who can connect
//	can use the GPU and its memory. So a worker's rpc-server ports accept
//	connections only from its Coordinator. On Linux this is one nftables
//	table of its own, inet nettrades_rpc:
//
//	  table inet nettrades_rpc {
//	    chain input {
//	      type filter hook input priority filter - 1; policy accept;
//	      tcp dport 50052-50059 ip saddr <Coordinator> accept
//	      tcp dport 50052-50059 drop
//	    }
//	  }
//
//	It runs just before the usual filter chains. Its accept only lets the
//	Coordinator's connections go on to the computer's other firewall rules
//	(an accept in one nftables chain does not skip the others); its drop
//	is final. So it never opens anything another firewall closes, and it
//	changes nothing for other ports.
//
//	Both addresses must be private (a LAN, or a WireGuard network): over the
//	internet a worker is reached only through WireGuard (ADR-009, #196).
//
//	Changing the firewall needs root. `nettrades-netsvc firewall apply`
//	does it, and with --persist saves the rule, a systemd unit that loads
//	it at boot, and a timer that loads it again every minute (KeepTimer,
//	#233). The worker checks the rule (Verify) before it starts rpc-server
//	and does not start it without one, and checks it again while
//	rpc-server runs.
//
//	Windows and macOS: not implemented; the worker role is installed on
//	Linux only.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package rpcfw

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"net/netip"
	"os/exec"
	"strconv"
	"strings"
)

// Table is the nftables table this package owns (family inet).
const Table = "nettrades_rpc"

// DefaultCount is how many ports from the first rpc-server port the rule
// covers: one per GPU, with room for up to eight GPUs.
const DefaultCount = 8

// maxCount keeps a mistyped count from covering half the port range.
const maxCount = 64

// Rule is the rule for one worker.
type Rule struct {
	Allow     netip.Addr // the Coordinator's address
	FirstPort int        // the first rpc-server port
	Count     int        // ports covered from FirstPort
}

var cgnat = netip.MustParsePrefix("100.64.0.0/10")

// privateAddr: an RFC 1918 or IPv6 unique-local address, or the shared
// address space VPNs use (100.64.0.0/10).
func privateAddr(a netip.Addr) bool {
	a = a.Unmap()
	return a.IsPrivate() || cgnat.Contains(a)
}

// CheckPrivate refuses an address a worker must not be reached from or
// listen on: anything that is not a private (LAN or WireGuard) address.
func CheckPrivate(what string, a netip.Addr) error {
	if !a.IsValid() {
		return fmt.Errorf("rpcfw: no %s address", what)
	}
	if !privateAddr(a) {
		return fmt.Errorf("rpcfw: the %s address %s is not a private (LAN or WireGuard) address; over the internet use WireGuard and its address", what, a)
	}
	return nil
}

func (r Rule) check() error {
	if err := CheckPrivate("Coordinator", r.Allow); err != nil {
		return err
	}
	if r.Count < 1 || r.Count > maxCount {
		return fmt.Errorf("rpcfw: port count %d is out of range (1 to %d)", r.Count, maxCount)
	}
	if r.FirstPort < 1024 || r.FirstPort+r.Count-1 > 65534 {
		return fmt.Errorf("rpcfw: ports %d+%d are out of range (1024 to 65534)", r.FirstPort, r.Count)
	}
	return nil
}

func (r Rule) ports() string {
	if r.Count == 1 {
		return strconv.Itoa(r.FirstPort)
	}
	return strconv.Itoa(r.FirstPort) + "-" + strconv.Itoa(r.FirstPort+r.Count-1)
}

func family(a netip.Addr) string {
	if a.Unmap().Is4() {
		return "ip"
	}
	return "ip6"
}

// ruleLines are the two rules of the chain, as nft lists them.
func (r Rule) ruleLines() (accept, drop string) {
	a := r.Allow.Unmap()
	return fmt.Sprintf("tcp dport %s %s saddr %s accept", r.ports(), family(a), a),
		fmt.Sprintf("tcp dport %s drop", r.ports())
}

// Ruleset is the nft script for r. Loading it replaces the table in one
// transaction (the empty "table" line makes "delete" safe when there is
// none yet), so loading it again is harmless.
func Ruleset(r Rule) (string, error) {
	if err := r.check(); err != nil {
		return "", err
	}
	accept, drop := r.ruleLines()
	return "table inet " + Table + "\n" +
		"delete table inet " + Table + "\n" +
		"table inet " + Table + " {\n" +
		"\tchain input {\n" +
		"\t\ttype filter hook input priority filter - 1; policy accept;\n" +
		"\t\t" + accept + "\n" +
		"\t\t" + drop + "\n" +
		"\t}\n" +
		"}\n", nil
}

// Runner runs nft with args and stdin, returning its output.
type Runner func(ctx context.Context, args []string, stdin string) (string, error)

// Nft runs the nft program found on PATH.
func Nft(ctx context.Context, args []string, stdin string) (string, error) {
	cmd := exec.CommandContext(ctx, "nft", args...)
	cmd.Stdin = strings.NewReader(stdin)
	var out, errb bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errb
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(errb.String())
		if msg == "" {
			msg = err.Error()
		}
		return out.String(), errors.New(msg)
	}
	return out.String(), nil
}

// Apply loads the rule.
func Apply(ctx context.Context, run Runner, r Rule) error {
	script, err := Ruleset(r)
	if err != nil {
		return err
	}
	if _, err := run(ctx, []string{"-f", "-"}, script); err != nil {
		return fmt.Errorf("rpcfw: nft: %w", err)
	}
	return nil
}

// Remove deletes the table; a table that is not there is not an error.
func Remove(ctx context.Context, run Runner) error {
	if _, err := run(ctx, []string{"delete", "table", "inet", Table}, ""); err != nil {
		if strings.Contains(err.Error(), "No such file or directory") {
			return nil
		}
		return fmt.Errorf("rpcfw: nft: %w", err)
	}
	return nil
}

// Verify checks the loaded table (needs root: nft lists tables only for an
// administrator). See VerifyText.
func Verify(ctx context.Context, run Runner, allow netip.Addr, first, count int) error {
	out, err := run(ctx, []string{"list", "table", "inet", Table}, "")
	if err != nil {
		return fmt.Errorf("rpcfw: no firewall rule for the rpc-server ports (%v)", err)
	}
	return VerifyText(out, allow, first, count)
}

// VerifyText checks a ruleset, as nft lists it or as saved by
// `firewall apply --persist` (the same chain text): it must admit only
// allow to ports first..first+count-1 and drop everything else to them.
// Any other rule in the chain, or a range that does not cover the ports,
// is an error.
func VerifyText(out string, allow netip.Addr, first, count int) error {
	var rules []string
	inChain := false
	for _, raw := range strings.Split(out, "\n") {
		line := strings.TrimSpace(raw)
		switch {
		case strings.HasPrefix(line, "chain input {"):
			inChain = true
		case line == "}":
			inChain = false
		case inChain && line != "" && !strings.HasPrefix(line, "type filter hook input"):
			rules = append(rules, line)
		}
	}
	if len(rules) != 2 {
		return fmt.Errorf("rpcfw: the %s table holds %d rules, not the 2 it should", Table, len(rules))
	}
	// Read the port range from the drop rule, then rebuild both lines.
	f := strings.Fields(rules[1])
	if len(f) != 4 || f[0] != "tcp" || f[1] != "dport" || f[3] != "drop" {
		return fmt.Errorf("rpcfw: unexpected rule %q", rules[1])
	}
	lo, hi, err := portRange(f[2])
	if err != nil {
		return err
	}
	if first < lo || first+count-1 > hi {
		return fmt.Errorf("rpcfw: the rule covers ports %d-%d, not %d-%d", lo, hi, first, first+count-1)
	}
	have := Rule{Allow: allow, FirstPort: lo, Count: hi - lo + 1}
	if err := have.check(); err != nil {
		return err
	}
	accept, drop := have.ruleLines()
	if rules[0] != accept || rules[1] != drop {
		return fmt.Errorf("rpcfw: the rule does not admit only %s (have %q, %q)", allow, rules[0], rules[1])
	}
	return nil
}

func portRange(s string) (int, int, error) {
	a, b, isRange := strings.Cut(s, "-")
	lo, err1 := strconv.Atoi(a)
	hi := lo
	var err2 error
	if isRange {
		hi, err2 = strconv.Atoi(b)
	}
	if err1 != nil || err2 != nil || hi < lo {
		return 0, 0, fmt.Errorf("rpcfw: unexpected port range %q", s)
	}
	return lo, hi, nil
}

// BootUnit is a systemd system unit that loads the saved rule at boot,
// after nftables.service (whose configuration usually starts by flushing
// every table).
func BootUnit(nft, ruleFile string) string {
	return `[Unit]
Description=NETTRADES GPU worker firewall: rpc-server ports for the Coordinator only
DefaultDependencies=no
Wants=network-pre.target
Before=network-pre.target
After=nftables.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=` + nft + ` -f ` + ruleFile + `
ExecStop=` + nft + ` delete table inet ` + Table + `

[Install]
WantedBy=multi-user.target
`
}

// KeepService is a systemd oneshot service that loads the saved rule again
// (#233). Loading replaces the table in one transaction (see Ruleset), so it
// changes nothing when the rule is already there. It has no ExecStop: it
// only ever puts the rule back.
func KeepService(nft, ruleFile string) string {
	return `[Unit]
Description=NETTRADES GPU worker firewall: reload the rule for the rpc-server ports
After=nftables.service

[Service]
Type=oneshot
ExecStart=` + nft + ` -f ` + ruleFile + `
`
}

// KeepTimer runs service (KeepService) a minute after boot and then every
// minute, so the rule is back within a minute if anything removes it, for
// example a firewall tool that reloads its own configuration.
func KeepTimer(service string) string {
	return `[Unit]
Description=NETTRADES GPU worker firewall: keep the rule for the rpc-server ports in force

[Timer]
OnBootSec=60s
OnUnitActiveSec=60s
AccuracySec=5s
Unit=` + service + `

[Install]
WantedBy=timers.target
`
}
