package updater

import (
	"encoding/json"
	"errors"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

// screen is an administration: what it was told last, and what it answers.
type screen struct {
	told   []Report
	answer Choices
}

func (f *fixture) screen() *screen {
	s := &screen{}
	f.fake.console = func(raw []byte) ([]byte, error) {
		var r Report
		if err := json.Unmarshal(raw, &r); err != nil {
			f.t.Fatal(err)
		}
		s.told = append(s.told, r)
		return json.Marshal(s.answer)
	}
	return s
}

func (s *screen) last() Report { return s.told[len(s.told)-1] }

func (f *fixture) run(want string) *State {
	f.t.Helper()
	if err := f.Run(f.t.Context()); err != nil {
		f.t.Fatal(err)
	}
	if got := f.fake.version(); got != want {
		f.t.Fatalf("installed %s, want %s", got, want)
	}
	st, err := f.store.load()
	if err != nil {
		f.t.Fatal(err)
	}
	return st
}

func ptr[T any](v T) *T { return &v }

func TestTheAdministrationApprovesAMajorVersion(t *testing.T) {
	f := newFixture(t)
	s := f.screen()
	f.publish("1.1.0", nil)
	f.publish("2.0.0", func(m *Manifest) { m.Changes = []string{"Sign-in looks different."} })
	f.run("1.1.0")
	if r := s.last(); r.Installed != "1.1.0" || r.Next == nil || r.Next.Version != "2.0.0" || r.Next.Changes[0] != "Sign-in looks different." || len(r.History) != 1 || r.Previous != "1.0.0" {
		t.Fatalf("%+v", r)
	}
	if !slices.ContainsFunc(s.told, func(r Report) bool { return r.Installing == "1.1.0" }) || s.last().Installing != "" {
		t.Fatal("the screen can't say when an update goes on")
	}

	// By day: known at once, installed in the next night.
	f.clock = f.clock.Add(10 * time.Hour)
	s.answer.Approval = &Approval{Major: 2, At: f.clock, By: "Ada"}
	if st := f.run("1.1.0"); st.approved() != 2 || st.Next.Result != "an administrator approved it" {
		t.Fatalf("%+v %+v", st.Approval, st.Next)
	}
	if r := s.last(); r.Approval.By != "Ada" || r.Next.Result != "an administrator approved it" {
		t.Fatalf("%+v", r)
	}
	f.clock = night.AddDate(0, 0, 1)
	if st := f.run("2.0.0"); st.approved() != 0 {
		t.Fatalf("%+v", st.Approval)
	}

	// Somebody goes back on this computer. The older approval, which the
	// administration still has, doesn't bring version 2 again.
	f.clock = f.clock.Add(time.Hour)
	if err := f.Rollback(t.Context(), "bob"); err != nil {
		t.Fatal(err)
	}
	f.publish("2.0.1", nil)
	f.clock = night.AddDate(0, 0, 2)
	f.run("1.1.0")
	if r := s.last(); r.Approval == nil || r.Approval.Major != 0 || r.Approval.By != "bob" {
		t.Fatalf("%+v", r.Approval)
	}
	// Until an administrator approves it again.
	s.answer.Approval = &Approval{Major: 2, At: f.clock.Add(time.Minute), By: "Ada"}
	f.clock = f.clock.Add(5 * time.Minute)
	f.run("2.0.1")
}

func TestTheAdministrationTakesAnApprovalBack(t *testing.T) {
	f := newFixture(t)
	s := f.screen()
	f.publish("2.0.0", nil)
	f.clock = f.clock.Add(-10 * time.Hour)
	s.answer.Approval = &Approval{Major: 2, At: f.clock, By: "Ada"}
	f.run("1.0.0")
	s.answer.Approval = &Approval{Major: 0, At: f.clock.Add(time.Hour), By: "Bob"}
	f.clock = night
	if st := f.run("1.0.0"); st.approved() != 0 || !strings.Contains(st.Next.Result, "administrator approves first") {
		t.Fatalf("%+v %+v", st.Approval, st.Next)
	}
}

func TestTheSettingsOfTheAdministration(t *testing.T) {
	f := newFixture(t)
	s := f.screen()
	f.publish("1.1.0", nil)
	s.answer.Settings = &Settings{WindowStart: ptr("12:00"), WindowEnd: ptr("14:00")}
	f.run("1.0.0") // it is 02:30
	if p := s.last().Policy; *p.WindowStart != "12:00" || !*p.Automatic || *p.Channel != ChannelStable {
		t.Fatalf("%+v", p)
	}
	// The policy file on this computer wins, and the screen can say so.
	name := filepath.Join(t.TempDir(), "updater.json")
	write(t, name, `{"window_start":"02:00","window_end":"04:00"}`)
	fixed, err := FixedBy(name)
	if err != nil || !slices.Equal(fixed, []string{"window_end", "window_start"}) {
		t.Fatalf("%v %v", fixed, err)
	}
	f.Fixed = fixed
	s.answer.Settings.Automatic = ptr(false)
	f.clock = f.clock.Add(5 * time.Minute)
	if st := f.run("1.0.0"); st.LastResult != "automatic updates are off" {
		t.Fatal(st.LastResult)
	}
	if r := s.last(); *r.Policy.WindowStart != "02:00" || *r.Policy.Automatic || len(r.Fixed) != 2 {
		t.Fatalf("%+v", r)
	}
	// A value that can't be is not taken over.
	s.answer.Settings = &Settings{DeferDays: ptr(1000)}
	f.clock = f.clock.Add(5 * time.Minute)
	if st := f.run("1.0.0"); st.Settings.DeferDays != nil || *st.Settings.Automatic {
		t.Fatalf("%+v", st.Settings)
	}
	// The administration doesn't answer: its last choice counts, and the log
	// says so once.
	f.fake.console = func([]byte) ([]byte, error) { return nil, errors.New("not running") }
	f.log.Reset()
	for range 3 {
		f.clock = f.clock.Add(24 * time.Hour)
		f.run("1.0.0")
	}
	if n := strings.Count(f.log.String(), "can't be asked"); n != 1 {
		t.Fatalf("%d times: %s", n, f.log)
	}
	// An answer that isn't one is the same.
	f.fake.console = func([]byte) ([]byte, error) { return []byte("Traceback"), nil }
	f.run("1.0.0")
	// Nothing chosen any more: the defaults.
	f.screen()
	f.clock = f.clock.Add(24 * time.Hour)
	f.run("1.1.0")
}

func TestAnAdministratorAsksForSomethingNow(t *testing.T) {
	f := newFixture(t)
	s := f.screen()
	f.publish("1.1.0", nil)
	f.clock = night.Add(10 * time.Hour)
	f.run("1.0.0") // the look of this day
	f.publish("1.2.0", nil)
	f.publish("2.0.0", nil)

	f.clock = f.clock.Add(time.Hour)
	s.answer.Asked = &Asked{What: "check", At: f.clock, By: "Ada"}
	f.run("1.0.0")
	if r := s.last(); r.Available != "1.2.0" || !r.CheckedAt.Equal(f.clock) {
		t.Fatalf("%+v", r)
	}
	// Once: the administration still has the wish.
	f.publish("1.3.0", nil)
	f.clock = f.clock.Add(5 * time.Minute)
	if st := f.run("1.0.0"); st.Available != "1.2.0" {
		t.Fatal(st.Available)
	}
	// Now, by day, but not the new major version.
	s.answer.Asked = &Asked{What: "install", At: f.clock, By: "Ada"}
	f.run("1.3.0")
	if a := f.last(); !a.ByHand {
		t.Fatalf("%+v", a)
	}
	s.answer.Approval = &Approval{Major: 2, At: f.clock, By: "Ada"}
	s.answer.Asked = &Asked{What: "install", At: f.clock.Add(time.Minute), By: "Ada"}
	f.clock = f.clock.Add(5 * time.Minute)
	f.run("2.0.0")
	// There is nothing newer.
	s.answer.Asked = &Asked{What: "install", At: f.clock.Add(time.Minute), By: "Ada"}
	f.clock = f.clock.Add(5 * time.Minute)
	f.run("2.0.0")
	// A wish of last week is over, and an unknown one is an error.
	s.answer.Asked = &Asked{What: "check", At: f.clock.Add(time.Minute), By: "Ada"}
	f.clock = f.clock.AddDate(0, 0, 7)
	if st := f.run("2.0.0"); st.AskedAt.Equal(s.answer.Asked.At) {
		t.Fatal("it is a week old")
	}
	s.answer.Asked = &Asked{What: "rm", At: f.clock, By: "Ada"}
	if err := f.Run(t.Context()); err == nil {
		t.Fatal("that is nothing the updater does")
	}
}

func TestTheInstallationsDoNotStartAtTheSameMinute(t *testing.T) {
	p := DefaultPolicy()
	early := 0
	for i := range 200 {
		id := strings.Repeat("x", i)
		if p.Open(night.Add(-30*time.Minute), id) {
			early++
		}
		if !p.Open(night.Add(-10*time.Minute), id) || p.Open(night.Add(-31*time.Minute), id) || p.Open(night.Add(90*time.Minute), id) {
			t.Fatalf("installation %d", i)
		}
	}
	if early > 20 {
		t.Fatalf("%d of 200 start when the window opens", early)
	}
	p.WindowStart, p.WindowEnd = "23:55", "00:05" // a short one, past midnight
	if !p.Open(time.Date(2027, 3, 10, 0, 1, 0, 0, time.Local), "x") {
		t.Fatal("the whole window passed")
	}
}
