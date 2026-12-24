package policy

import (
	"encoding/json"
	"errors"
	"testing"
	"time"
)

// #102: the memory check before a model loads is Strict, Balanced (the
// default) or Off. On a NODE on its own the person chooses; on an enrolled
// NODE the stricter of the person's and the Coordinator's choice is in
// force, and the person can't choose looser than the Coordinator.

func TestTheMemoryCheckIsBalancedByDefault(t *testing.T) {
	if e := Combine(DefaultSettings(), false, nil, t0); e.MemoryCheck != "balanced" {
		t.Fatalf("standalone default = %q", e.MemoryCheck)
	}
	if e := Combine(DefaultSettings(), true, org(ModeSovereign, DefaultFormats(), t0), t0); e.MemoryCheck != "balanced" {
		t.Fatalf("enrolled, nothing set = %q", e.MemoryCheck)
	}
}

func TestStandaloneUsesItsOwnMemoryCheck(t *testing.T) {
	for _, m := range []string{"off", "balanced", "strict"} {
		if e := Combine(Settings{MemoryCheck: m}, false, nil, t0); e.MemoryCheck != m {
			t.Fatalf("%s: %q", m, e.MemoryCheck)
		}
	}
}

func TestTheStricterMemoryCheckWinsOnAnEnrolledNode(t *testing.T) {
	cases := []struct{ local, org, want string }{
		{"", "strict", "strict"},
		{"off", "", "off"},
		{"strict", "off", "strict"},
		{"balanced", "strict", "strict"},
	}
	for _, c := range cases {
		o := org(ModeSovereign, DefaultFormats(), t0)
		o.MemoryCheck = c.org
		e := Combine(Settings{MemoryCheck: c.local}, true, o, t0)
		if e.MemoryCheck != c.want {
			t.Errorf("local %q, org %q: %q, want %q", c.local, c.org, e.MemoryCheck, c.want)
		}
		if e.Organisation == nil || e.Organisation.MemoryCheck != c.org {
			t.Errorf("the organisation's choice is shown: %+v", e.Organisation)
		}
	}
}

func TestAPatchSetsAndClearsTheMemoryCheck(t *testing.T) {
	s, err := Open(t.TempDir(), false)
	if err != nil {
		t.Fatal(err)
	}
	var p Patch
	if err := json.Unmarshal([]byte(`{"memory_check":"strict"}`), &p); err != nil {
		t.Fatal(err)
	}
	if err := s.Apply(p); err != nil {
		t.Fatal(err)
	}
	if s.Settings().MemoryCheck != "strict" || s.Settings().Mode != "" {
		t.Fatalf("only memory_check changes: %+v", s.Settings())
	}
	if err := json.Unmarshal([]byte(`{"memory_check":null}`), &p); err != nil {
		t.Fatal(err)
	}
	if err := s.Apply(p); err != nil || s.Settings().MemoryCheck != "" {
		t.Fatalf("null clears it: %v %+v", err, s.Settings())
	}
	for _, bad := range []string{`{"memory_check":"loose"}`, `{"memory_check":3}`} {
		if err := json.Unmarshal([]byte(bad), &p); err == nil {
			t.Errorf("%s must be refused", bad)
		}
	}
}

func TestTheMemoryCheckCantBeLoosenedBeyondTheCoordinator(t *testing.T) {
	s, err := Open(t.TempDir(), true)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.SetOrg(Org{Mode: ModeSovereign, Formats: DefaultFormats(), MemoryCheck: "balanced", ReceivedAt: time.Now()}); err != nil {
		t.Fatal(err)
	}
	var off, strict Patch
	json.Unmarshal([]byte(`{"memory_check":"off"}`), &off)
	json.Unmarshal([]byte(`{"memory_check":"strict"}`), &strict)
	if err := s.Apply(off); !errors.Is(err, ErrSetByOrganisation) {
		t.Fatalf("off when the Coordinator says balanced: %v", err)
	}
	if err := s.Apply(strict); err != nil {
		t.Fatalf("stricter is always allowed: %v", err)
	}
	if err := CheckLocal(Settings{MemoryCheck: "off"}, true, &Org{MemoryCheck: "strict"}, t0); !errors.Is(err, ErrSetByOrganisation) {
		t.Fatalf("CheckLocal: %v", err)
	}
	if err := (Settings{MemoryCheck: "nonsense"}).Validate(); err == nil {
		t.Error("an unknown setting must not validate")
	}
}
