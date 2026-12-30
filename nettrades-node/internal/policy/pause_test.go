package policy

import (
	"testing"
	"time"
)

func TestAPause(t *testing.T) {
	end := t0.Add(time.Hour)
	at := end.Format(time.RFC3339)
	for _, enrolled := range []bool{false, true} { // an organisation has no say in it
		dir := t.TempDir()
		s, err := Open(dir, enrolled)
		if err != nil {
			t.Fatal(err)
		}
		is := func(when string, now time.Time, want string) {
			t.Helper()
			if got := s.Effective(now).PausedUntil; got != want {
				t.Errorf("%s: %q", when, got)
			}
		}
		is("at first", t0, "")
		if err := patch(t, s, `{"paused_until": "`+at+`"}`); err != nil {
			t.Fatal(err)
		}
		for _, bad := range []string{`"tomorrow"`, "60", "true", `"2026-12-31"`} {
			if err := patch(t, s, `{"paused_until": `+bad+`}`); err == nil {
				t.Errorf("%s was taken", bad)
			}
		}
		if s, err = Open(dir, enrolled); err != nil {
			t.Fatal(err)
		}
		is("after a restart", end.Add(-time.Second), at)
		is("at its end", end, "")
		if err := patch(t, s, `{"paused_until": "resumed"}`); err != nil {
			t.Fatal(err)
		}
		is("without an end", t0.AddDate(1, 0, 0), UntilResumed)
		if err := patch(t, s, `{"paused_until": null}`); err != nil {
			t.Fatal(err)
		}
		is("ended by the person", t0, "")
	}
}
