package presence

import (
	"context"
	"errors"
	"strings"
	"testing"
)

func TestTheSessionsOfLogind(t *testing.T) {
	const (
		desk   = "Seat=seat0\nClass=user\nActive=yes\nLockedHint=no\n"
		locked = "Seat=seat0\nClass=user\nActive=yes\nLockedHint=yes\n"
		behind = "Seat=seat0\nClass=user\nActive=no\nLockedHint=no\n"
		ssh    = "Seat=\nClass=user\nActive=yes\nLockedHint=no\n"
		signIn = "Seat=seat0\nClass=greeter\nActive=yes\nLockedHint=no\n"
		system = "Seat=\nClass=manager\nActive=yes\nLockedHint=no\n"
	)
	for name, c := range map[string]struct {
		said []string
		want bool
	}{
		"a server, nobody signed in":       {nil, false},
		"somebody at the desk":             {[]string{desk}, true},
		"locked":                           {[]string{locked}, false},
		"somebody over SSH":                {[]string{ssh, system}, false},
		"the screen where people sign in":  {[]string{signIn}, false},
		"one locked, another person works": {[]string{behind, locked, desk}, true},
		"over SSH, and one at the desk":    {[]string{ssh, desk}, true},
	} {
		got, err := sessions(context.Background(), func(_ context.Context, args ...string) (string, error) {
			if args[0] == "list-sessions" {
				return strings.Repeat("  4 1000 somebody seat0 - active no -\n", len(c.said)), nil
			}
			return strings.Join(c.said, "\n"), nil
		})
		if err != nil || got != c.want {
			t.Errorf("%s: somebody=%v (%v), want %v", name, got, err, c.want)
		}
	}
	for _, fails := range []string{"list-sessions", "show-session"} {
		got, err := sessions(context.Background(), func(_ context.Context, args ...string) (string, error) {
			if args[0] == fails {
				return "", errors.New("no logind")
			}
			return "1 1000 x\n", nil
		})
		if !got || err == nil {
			t.Errorf("%s fails: somebody=%v, err=%v", fails, got, err)
		}
	}
}
