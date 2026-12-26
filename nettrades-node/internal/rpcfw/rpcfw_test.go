package rpcfw

import (
	"context"
	"errors"
	"net/netip"
	"strings"
	"testing"
)

func rule(ip string) Rule {
	return Rule{Allow: netip.MustParseAddr(ip), FirstPort: 50052, Count: 8}
}

// The generated rule names only the Coordinator's address (#196 acceptance).
func TestRulesetAdmitsOnlyTheCoordinator(t *testing.T) {
	got, err := Ruleset(rule("10.44.0.1"))
	if err != nil {
		t.Fatal(err)
	}
	want := `table inet nettrades_rpc
delete table inet nettrades_rpc
table inet nettrades_rpc {
	chain input {
		type filter hook input priority filter - 1; policy accept;
		tcp dport 50052-50059 ip saddr 10.44.0.1 accept
		tcp dport 50052-50059 drop
	}
}
`
	if got != want {
		t.Fatalf("ruleset:\n%s\nwant:\n%s", got, want)
	}
	// Exactly one address appears, and it is the Coordinator's.
	if n := strings.Count(got, "saddr"); n != 1 {
		t.Fatalf("%d saddr matches, want 1", n)
	}

	six, err := Ruleset(Rule{Allow: netip.MustParseAddr("fd00::1"), FirstPort: 50052, Count: 1})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(six, "tcp dport 50052 ip6 saddr fd00::1 accept") || !strings.Contains(six, "tcp dport 50052 drop") {
		t.Fatalf("IPv6 / single port:\n%s", six)
	}
}

// Over the internet a worker is reached only through WireGuard, so the
// Coordinator's address must be a private one (LAN or WireGuard).
func TestRuleRefusesAddressesThatAreNotPrivate(t *testing.T) {
	for _, ip := range []string{"8.8.8.8", "0.0.0.0", "::", "224.0.0.1", "169.254.1.1", "2001:db8::1", "127.0.0.1"} {
		if _, err := Ruleset(rule(ip)); err == nil {
			t.Errorf("%s accepted", ip)
		}
	}
	for _, ip := range []string{"10.44.0.1", "192.168.1.5", "172.16.3.4", "100.64.0.9", "fd12::7"} {
		if _, err := Ruleset(rule(ip)); err != nil {
			t.Errorf("%s refused: %v", ip, err)
		}
	}
	if _, err := Ruleset(Rule{}); err == nil {
		t.Error("an empty rule was accepted")
	}
	for _, r := range []Rule{
		{Allow: netip.MustParseAddr("10.0.0.1"), FirstPort: 80, Count: 1},
		{Allow: netip.MustParseAddr("10.0.0.1"), FirstPort: 65530, Count: 10},
		{Allow: netip.MustParseAddr("10.0.0.1"), FirstPort: 50052, Count: 0},
		{Allow: netip.MustParseAddr("10.0.0.1"), FirstPort: 50052, Count: 65},
	} {
		if _, err := Ruleset(r); err == nil {
			t.Errorf("ports %d+%d accepted", r.FirstPort, r.Count)
		}
	}
}

// The listing as nft prints it (taken from nftables 1.0.9).
const listed = `table inet nettrades_rpc {
	chain input {
		type filter hook input priority filter - 1; policy accept;
		tcp dport 50052-50059 ip saddr 10.44.0.1 accept
		tcp dport 50052-50059 drop
	}
}
`

func fakeNft(out string, err error) Runner {
	return func(_ context.Context, args []string, _ string) (string, error) {
		if strings.Join(args, " ") != "list table inet nettrades_rpc" {
			return "", errors.New("unexpected nft call: " + strings.Join(args, " "))
		}
		return out, err
	}
}

func TestVerifyAcceptsTheRuleThatCoversThePorts(t *testing.T) {
	ctx := context.Background()
	if err := Verify(ctx, fakeNft(listed, nil), netip.MustParseAddr("10.44.0.1"), 50052, 2); err != nil {
		t.Fatal(err)
	}
}

func TestVerifyRefusesAnythingElse(t *testing.T) {
	ctx := context.Background()
	coord := netip.MustParseAddr("10.44.0.1")
	cases := map[string]struct {
		out   string
		err   error
		coord netip.Addr
		first int
		count int
	}{
		"no table":            {"", errors.New("Error: No such file or directory"), coord, 50052, 1},
		"another address":     {listed, nil, netip.MustParseAddr("10.44.0.2"), 50052, 1},
		"ports not covered":   {listed, nil, coord, 50058, 4},
		"extra accept added":  {strings.Replace(listed, "\t\ttcp dport 50052-50059 drop", "\t\ttcp dport 50052-50059 ip saddr 10.9.9.9 accept\n\t\ttcp dport 50052-50059 drop", 1), nil, coord, 50052, 1},
		"drop missing":        {strings.Replace(listed, "\t\ttcp dport 50052-50059 drop\n", "", 1), nil, coord, 50052, 1},
		"policy drop changed": {strings.Replace(listed, "tcp dport 50052-50059 drop", "tcp dport 50052-50059 counter accept", 1), nil, coord, 50052, 1},
	}
	for name, c := range cases {
		if err := Verify(ctx, fakeNft(c.out, c.err), c.coord, c.first, c.count); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

// The saved rule file (what `firewall apply --persist` writes) is checked
// the same way as the live table, for a worker that is not root.
func TestVerifyTextReadsTheSavedRuleFile(t *testing.T) {
	saved, _ := Ruleset(rule("10.44.0.1"))
	if err := VerifyText(saved, netip.MustParseAddr("10.44.0.1"), 50052, 8); err != nil {
		t.Fatal(err)
	}
	if err := VerifyText(saved, netip.MustParseAddr("10.44.0.9"), 50052, 1); err == nil {
		t.Fatal("another address accepted")
	}
}

func TestApplyAndRemoveUseNft(t *testing.T) {
	var calls []string
	var stdin string
	run := func(_ context.Context, args []string, in string) (string, error) {
		calls = append(calls, strings.Join(args, " "))
		stdin = in
		if args[0] == "delete" {
			return "", errors.New("Error: No such file or directory; did you mean table 'x'?")
		}
		return "", nil
	}
	if err := Apply(context.Background(), run, rule("10.44.0.1")); err != nil {
		t.Fatal(err)
	}
	if calls[0] != "-f -" || !strings.Contains(stdin, "ip saddr 10.44.0.1 accept") {
		t.Fatalf("apply: %v %q", calls, stdin)
	}
	// Removing a table that is not there is not an error.
	if err := Remove(context.Background(), run); err != nil {
		t.Fatal(err)
	}
	if calls[1] != "delete table inet nettrades_rpc" {
		t.Fatalf("remove: %v", calls)
	}
}

func TestBootUnitReloadsTheSavedRule(t *testing.T) {
	u := BootUnit("/usr/sbin/nft", "/etc/nettrades/rpc-firewall.nft")
	for _, want := range []string{
		"ExecStart=/usr/sbin/nft -f /etc/nettrades/rpc-firewall.nft",
		"ExecStop=/usr/sbin/nft delete table inet nettrades_rpc",
		"After=nftables.service",
		"Type=oneshot",
		"WantedBy=multi-user.target",
	} {
		if !strings.Contains(u, want) {
			t.Errorf("unit lacks %q:\n%s", want, u)
		}
	}
}

// The keep timer reloads the saved rule every minute (#233). Its service
// only loads the rule: stopping it must never take the rule away.
func TestKeepUnitsReloadTheSavedRuleEveryMinute(t *testing.T) {
	s := KeepService("/usr/sbin/nft", "/etc/nettrades/rpc-firewall.nft")
	for _, want := range []string{
		"Type=oneshot",
		"ExecStart=/usr/sbin/nft -f /etc/nettrades/rpc-firewall.nft",
		"After=nftables.service",
	} {
		if !strings.Contains(s, want) {
			t.Errorf("service lacks %q:\n%s", want, s)
		}
	}
	if strings.Contains(s, "ExecStop") || strings.Contains(s, "delete") {
		t.Errorf("the keep service must never remove the rule:\n%s", s)
	}
	tm := KeepTimer("nettrades-rpc-firewall-keep.service")
	for _, want := range []string{
		"OnBootSec=",
		"OnUnitActiveSec=60s",
		"AccuracySec=",
		"Unit=nettrades-rpc-firewall-keep.service",
		"WantedBy=timers.target",
	} {
		if !strings.Contains(tm, want) {
			t.Errorf("timer lacks %q:\n%s", want, tm)
		}
	}
}
