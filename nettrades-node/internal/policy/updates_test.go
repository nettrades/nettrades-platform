package policy

import (
	"testing"
	"time"
)

func TestTheRuleForUpdatesIsTheOrganisations(t *testing.T) {
	now := time.Now()
	if e := Combine(Settings{}, false, nil, now); e.Organisation != nil {
		t.Fatal("a NODE on its own has a rule of an organisation")
	}
	// Before the first answer nothing is looked for.
	if u := Combine(Settings{}, true, nil, now).Organisation.Updates; u == nil || u.ByThemselves {
		t.Fatalf("before the first answer: %+v", u)
	}
	// A Coordinator from before there was a rule has none.
	if u := Combine(Settings{}, true, &Org{Mode: ModeSovereign}, now).Organisation.Updates; u != nil {
		t.Fatalf("an older Coordinator: %+v", u)
	}
	// It goes on counting when the Coordinator has been away for long.
	org := &Org{Mode: ModeCloud, Updates: &UpdateRule{ByThemselves: true, WaitDays: 7, Major: 2}, ReceivedAt: now.Add(-90 * 24 * time.Hour)}
	if u := Combine(Settings{}, true, org, now).Organisation.Updates; *u != (UpdateRule{true, 7, 2}) {
		t.Fatalf("without a connection: %+v", u)
	}
}

func TestAWaitThatCannotBeIsTheNearestOne(t *testing.T) {
	for days, want := range map[int]int{-1: 0, 0: 0, 7: 7, 30: 30, 31: 30} {
		if got := KnownUpdates(&UpdateRule{ByThemselves: true, WaitDays: days}); got.WaitDays != want || !got.ByThemselves {
			t.Errorf("%d days: %+v", days, got)
		}
	}
	if got := KnownUpdates(&UpdateRule{Major: -1}); got.Major != 0 {
		t.Errorf("a major version that can't be: %+v", got)
	}
	if KnownUpdates(nil) != nil {
		t.Error("no rule became one")
	}
}

func TestTheRuleForUpdatesIsThereAfterARestart(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.SetOrg(Org{Mode: ModeHybrid, Updates: &UpdateRule{WaitDays: 3}, ReceivedAt: time.Now()}); err != nil {
		t.Fatal(err)
	}
	again, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	if u := again.Effective(time.Now()).Organisation.Updates; u == nil || *u != (UpdateRule{false, 3, 0}) {
		t.Fatalf("after a restart: %+v", u)
	}
}
