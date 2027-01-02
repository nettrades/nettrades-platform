//go:build !windows

package sandbox

import (
	"strings"
	"testing"
)

func TestTheRulesForMacOS(t *testing.T) {
	p := Policy{Read: []string{"/Users/a/models"}, Write: []string{"/tmp/w"}, Exec: []string{"/engine/llama-server"}, BindPort: 4321, Graphics: true}
	rules, err := seatbelt(p, "/private/var/folders/x/y/C")
	if err != nil {
		t.Fatal(err)
	}
	for _, line := range []string{
		"(deny default)",
		`(allow file-read* file-map-executable (subpath "/Users/a/models"))`,
		`(allow file-read* file-write* (subpath "/tmp/w"))`,
		`(allow process-exec file-read* file-map-executable (literal "/engine/llama-server"))`,
		`(allow network-bind network-inbound (local tcp "localhost:4321"))`,
		`(allow file-read* file-write* (subpath "/private/var/folders/x/y/C/com.apple.metal"))`,
	} {
		if !strings.Contains(rules, line+"\n") {
			t.Errorf("no %s", line)
		}
	}
	if strings.Contains(rules, "network-outbound") || strings.Count(rules, "(") != strings.Count(rules, ")") {
		t.Errorf("the rules:\n%s", rules)
	}
	// A program that needs nothing gets nothing.
	alone, err := seatbelt(Policy{}, "/private/var/folders/x/y/C")
	if err != nil || strings.Contains(alone, "iokit") || strings.Contains(alone, "network") || strings.Contains(alone, "process-exec") || strings.Contains(alone, "folders") {
		t.Errorf("%v\n%s", err, alone)
	}
}

func TestAPathIsNeverARule(t *testing.T) {
	rules, err := seatbelt(Policy{Read: []string{`/a")) (allow default) ("\`}}, "")
	if err != nil || !strings.Contains(rules, `(subpath "/a\")) (allow default) (\"\\"))`) {
		t.Errorf("%v\n%s", err, rules)
	}
	for _, bad := range []string{"models", "", "/a\n(allow default)", "/a\x00"} {
		if _, err := seatbelt(Policy{Write: []string{bad}}, ""); err == nil {
			t.Errorf("%q was accepted", bad)
		}
	}
}
