package presence

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"testing"
	"time"
)

var now = time.UnixMicro(1_800_000_000_000_000)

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
		got, err := sessions(context.Background(), now, func(_ context.Context, args ...string) (string, error) {
			if args[0] == "list-sessions" {
				return strings.Repeat("  4 1000 somebody seat0 - active no -\n", len(c.said)), nil
			}
			return strings.Join(c.said, "\n"), nil
		})
		if err != nil || got.Somebody != c.want {
			t.Errorf("%s: somebody=%v (%v), want %v", name, got.Somebody, err, c.want)
		}
	}
	for _, fails := range []string{"list-sessions", "show-session"} {
		got, err := sessions(context.Background(), now, func(_ context.Context, args ...string) (string, error) {
			if args[0] == fails {
				return "", errors.New("no logind")
			}
			return "1 1000 x\n", nil
		})
		if !got.Somebody || err == nil {
			t.Errorf("%s fails: somebody=%v, err=%v", fails, got.Somebody, err)
		}
	}
}

func TestHowLongNobodyTouchedAnything(t *testing.T) {
	desk := func(hint string, minutesAgo int64) string {
		return fmt.Sprintf("Seat=seat0\nClass=user\nActive=yes\nLockedHint=no\nIdleHint=%s\nIdleSinceHint=%d\n", hint, now.Add(-time.Duration(minutesAgo)*time.Minute).UnixMicro())
	}
	for name, c := range map[string]struct {
		said []string
		held string
		want State
	}{
		"works":                       {[]string{desk("no", 30)}, "", State{Somebody: true}},
		"away":                        {[]string{desk("yes", 30)}, "", State{Somebody: true, Idle: 30 * time.Minute}},
		"the clock was set back":      {[]string{desk("yes", -5)}, "", State{Somebody: true}},
		"two screens, the later one":  {[]string{desk("yes", 30), desk("yes", 7)}, "", State{Somebody: true, Idle: 7 * time.Minute}},
		"two screens, one is used":    {[]string{desk("yes", 30), desk("no", 0)}, "", State{Somebody: true}},
		"a film":                      {[]string{desk("yes", 30)}, "sleep:idle", State{Somebody: true, Idle: 30 * time.Minute, KeptOn: true}},
		"an update holds off a stop":  {[]string{desk("yes", 30)}, "shutdown:sleep", State{Somebody: true, Idle: 30 * time.Minute}},
		"what holds it can't be read": {[]string{desk("yes", 30)}, "fails", State{Somebody: true, Idle: 30 * time.Minute, KeptOn: true}},
	} {
		got, err := sessions(context.Background(), now, func(_ context.Context, args ...string) (string, error) {
			switch {
			case args[0] == "list-sessions":
				return strings.Repeat("4 1000 x\n", len(c.said)), nil
			case slices.Contains(args, "BlockInhibited"):
				if c.held == "fails" {
					return "", errors.New("no logind")
				}
				return "BlockInhibited=" + c.held + "\n", nil
			}
			return strings.Join(c.said, "\n"), nil
		})
		if err != nil || got != c.want {
			t.Errorf("%s: %+v (%v), want %+v", name, got, err, c.want)
		}
	}
}
