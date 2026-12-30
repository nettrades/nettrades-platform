package policy

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"sync"
	"testing"
	"time"
)

var t0 = time.Date(2026, 12, 18, 12, 0, 0, 0, time.UTC)

func fp(f Formats) *Formats { return &f }

func org(mode string, f Formats, at time.Time) *Org {
	return &Org{Mode: mode, Formats: f, ReceivedAt: at}
}

func TestDefaultsAreChatCompletionsOnlyAndSovereign(t *testing.T) {
	e := Combine(DefaultSettings(), false, nil, t0)
	if e.Mode != ModeSovereign || e.Formats != (Formats{ChatCompletions: true}) {
		t.Fatalf("defaults = %+v", e)
	}
}

// With no local limits, an enrolled NODE follows its Coordinator, looser
// or stricter.
func TestUnsetLocalSettingsFollowTheOrganisation(t *testing.T) {
	o := org(ModeCloud, Formats{Responses: true, Messages: true}, t0)
	e := Combine(DefaultSettings(), true, o, t0)
	if e.Mode != ModeCloud || e.Formats != (Formats{Responses: true, Messages: true}) {
		t.Fatalf("effective = %+v", e)
	}
	if err := CheckLocal(DefaultSettings(), true, org(ModeSovereign, Formats{}, t0), t0); err != nil {
		t.Fatal(err)
	}
}

func TestStandaloneNodeUsesItsOwnSettings(t *testing.T) {
	local := Settings{Mode: ModeHybrid, Formats: fp(Formats{ChatCompletions: true, Messages: true})}
	e := Combine(local, false, nil, t0)
	if e.Mode != ModeHybrid || e.Formats != *local.Formats || e.Organisation != nil {
		t.Fatalf("effective = %+v", e)
	}
}

func TestStricterWinsOnAnEnrolledNode(t *testing.T) {
	local := Settings{Mode: ModeSovereign, Formats: fp(Formats{ChatCompletions: true, Responses: true, Messages: false})}
	o := org(ModeCloud, Formats{ChatCompletions: true, Responses: false, Messages: true}, t0)
	e := Combine(local, true, o, t0.Add(time.Minute))
	if e.Mode != ModeSovereign {
		t.Fatalf("mode = %q, want the stricter local sovereign", e.Mode)
	}
	if e.Formats != (Formats{ChatCompletions: true}) {
		t.Fatalf("formats = %+v, want only those both allow", e.Formats)
	}
	if e.Organisation == nil || e.Organisation.Mode != ModeCloud {
		t.Fatalf("organisation view = %+v", e.Organisation)
	}
}

func TestLocalCannotSwitchOnAFormatTheCoordinatorSwitchedOff(t *testing.T) {
	o := org(ModeCloud, Formats{ChatCompletions: true}, t0)
	err := CheckLocal(Settings{Mode: ModeSovereign, Formats: fp(Formats{ChatCompletions: true, Messages: true})}, true, o, t0)
	if !errors.Is(err, ErrSetByOrganisation) {
		t.Fatalf("err = %v, want ErrSetByOrganisation", err)
	}
	// Switching one off is always allowed.
	if err := CheckLocal(Settings{Mode: ModeSovereign, Formats: fp(Formats{})}, true, o, t0); err != nil {
		t.Fatal(err)
	}
}

func TestLocalCannotLoosenTheMode(t *testing.T) {
	o := org(ModeHybrid, DefaultFormats(), t0)
	err := CheckLocal(Settings{Mode: ModeCloud, Formats: fp(DefaultFormats())}, true, o, t0)
	if !errors.Is(err, ErrSetByOrganisation) {
		t.Fatalf("err = %v", err)
	}
	if err.Error() == ErrSetByOrganisation.Error() {
		t.Fatalf("the error should say which setting: %v", err)
	}
	if err := CheckLocal(Settings{Mode: ModeHybrid, Formats: fp(DefaultFormats())}, true, o, t0); err != nil {
		t.Fatal(err)
	}
}

func TestEnrolledBeforeTheFirstAnswerIsSovereignWithDefaults(t *testing.T) {
	err := CheckLocal(Settings{Mode: ModeHybrid, Formats: fp(DefaultFormats())}, true, nil, t0)
	if !errors.Is(err, ErrSetByOrganisation) {
		t.Fatalf("err = %v", err)
	}
	e := Combine(Settings{Mode: ModeCloud, Formats: fp(Formats{true, true, true})}, true, nil, t0)
	if e.Mode != ModeSovereign || e.Formats != DefaultFormats() {
		t.Fatalf("effective = %+v", e)
	}
}

func TestALooserModeLapsesButFormatsAreKept(t *testing.T) {
	o := org(ModeCloud, Formats{ChatCompletions: true, Messages: true}, t0)
	local := Settings{Mode: ModeCloud, Formats: fp(Formats{ChatCompletions: true, Messages: true})}
	if e := Combine(local, true, o, t0.Add(14*time.Minute)); e.Mode != ModeCloud {
		t.Fatalf("within the lapse: %q", e.Mode)
	}
	e := Combine(local, true, o, t0.Add(16*time.Minute))
	if e.Mode != ModeSovereign || !e.ModeLapsed {
		t.Fatalf("after the lapse: %+v", e)
	}
	// The last policy still applies to the formats: local models carry on.
	if !e.Formats.Messages || !e.Formats.ChatCompletions {
		t.Fatalf("formats after the lapse: %+v", e.Formats)
	}
}

func TestTheCoordinatorSetsTheLapseTime(t *testing.T) {
	o := org(ModeHybrid, DefaultFormats(), t0)
	o.LapseSeconds = 60
	local := Settings{Mode: ModeHybrid, Formats: fp(DefaultFormats())}
	if e := Combine(local, true, o, t0.Add(2*time.Minute)); e.Mode != ModeSovereign {
		t.Fatalf("mode = %q", e.Mode)
	}
}

func TestUnknownModesAreSovereign(t *testing.T) {
	if KnownMode("open") != ModeSovereign || KnownMode("") != ModeSovereign || KnownMode(ModeCloud) != ModeCloud {
		t.Fatal("KnownMode")
	}
	if err := (Settings{Mode: "open", Formats: fp(DefaultFormats())}).Validate(); err == nil {
		t.Fatal("an unknown mode is a bad setting")
	}
}

func TestFormatForPath(t *testing.T) {
	cases := map[string]string{
		"/v1/chat/completions":      FormatChatCompletions,
		"/v1/responses":             FormatResponses,
		"/v1/messages":              FormatMessages,
		"/v1/messages/count_tokens": FormatMessages,
		"/v1/models":                "",
	}
	for p, want := range cases {
		if got := FormatForPath(p); got != want {
			t.Errorf("%s: %q, want %q", p, got, want)
		}
	}
	f := Formats{Responses: true}
	if !f.Allows(FormatResponses) || f.Allows(FormatMessages) || f.Allows("other") {
		t.Fatal("Allows")
	}
}

func TestStoreKeepsSettingsAndTheLastPolicyAcrossRestarts(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	s.SetOrg(Org{Mode: ModeCloud, Formats: Formats{ChatCompletions: true, Messages: true}, ReceivedAt: t0})
	if err := s.SetSettings(Settings{Mode: ModeHybrid, Formats: fp(Formats{ChatCompletions: true, Messages: true})}, t0); err != nil {
		t.Fatal(err)
	}
	// A looser local setting is refused and leaves the stored one alone.
	if err := s.SetSettings(Settings{Mode: ModeCloud, Formats: fp(Formats{true, true, true})}, t0); !errors.Is(err, ErrSetByOrganisation) {
		t.Fatalf("err = %v", err)
	}

	s2, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	e := s2.Effective(t0.Add(time.Minute))
	if e.Mode != ModeHybrid || e.Formats != (Formats{ChatCompletions: true, Messages: true}) {
		t.Fatalf("after restart: %+v", e)
	}
	if runtime.GOOS != "windows" {
		for _, f := range []string{settingsFile, orgFile} {
			fi, err := os.Stat(filepath.Join(dir, f))
			if err != nil {
				t.Fatal(err)
			}
			if fi.Mode().Perm() != 0o600 {
				t.Fatalf("%s mode = %v", f, fi.Mode().Perm())
			}
		}
	}
}

func TestAStoredPolicyThatCantBeReadIsTheStrictest(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, orgFile), []byte("{not json"), 0o600); err != nil {
		t.Fatal(err)
	}
	s, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	e := s.Effective(t0)
	if e.Mode != ModeSovereign || e.Formats != (Formats{}) {
		t.Fatalf("effective = %+v, want sovereign and every format off", e)
	}
}

func TestBadLocalSettingsFileFallsBackToDefaults(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, settingsFile), []byte(`{"operational_mode":"open"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	s, err := Open(dir, false)
	if err != nil {
		t.Fatal(err)
	}
	if got := s.Settings(); got.Mode != "" || got.Formats != nil {
		t.Fatalf("settings = %+v", got)
	}
}

// Patches to different fields at the same time both take effect: Apply
// reads, merges and saves under one lock.
func TestConcurrentPatchesToDifferentFieldsBothSurvive(t *testing.T) {
	for i := 0; i < 50; i++ {
		dir := t.TempDir()
		s, err := Open(dir, false)
		if err != nil {
			t.Fatal(err)
		}
		var mode, responses Patch
		if err := json.Unmarshal([]byte(`{"operational_mode":"hybrid"}`), &mode); err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal([]byte(`{"api_formats":{"responses":true}}`), &responses); err != nil {
			t.Fatal(err)
		}
		var wg sync.WaitGroup
		for _, p := range []Patch{mode, responses} {
			wg.Add(1)
			go func(p Patch) {
				defer wg.Done()
				if err := s.Apply(p); err != nil {
					t.Error(err)
				}
			}(p)
		}
		wg.Wait()
		got := s.Settings()
		want := Formats{ChatCompletions: true, Responses: true}
		if got.Mode != ModeHybrid || got.Formats == nil || *got.Formats != want {
			t.Fatalf("run %d: %+v", i, got)
		}
		again, err := Open(dir, false)
		if err != nil {
			t.Fatal(err)
		}
		if a := again.Settings(); a.Mode != ModeHybrid || a.Formats == nil || *a.Formats != want {
			t.Fatalf("run %d on disk: %+v", i, a)
		}
	}
}

// Only what a patch switches on is checked against the Coordinator: a
// patch that switches a format off is allowed while the stored settings
// still hold a format the Coordinator turned off later.
func TestAPatchIsCheckedOnlyForWhatItLoosens(t *testing.T) {
	s, err := Open(t.TempDir(), true)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.SetOrg(Org{Mode: ModeCloud, Formats: Formats{ChatCompletions: true, Responses: true, Messages: true}, ReceivedAt: time.Now()}); err != nil {
		t.Fatal(err)
	}
	var on Patch
	json.Unmarshal([]byte(`{"api_formats":{"messages":true}}`), &on)
	if err := s.Apply(on); err != nil {
		t.Fatal(err)
	}
	// The Coordinator switches Messages off afterwards.
	s.SetOrg(Org{Mode: ModeCloud, Formats: Formats{ChatCompletions: true, Responses: true}, ReceivedAt: time.Now()})
	var off Patch
	json.Unmarshal([]byte(`{"api_formats":{"responses":false}}`), &off)
	if err := s.Apply(off); err != nil {
		t.Fatalf("switching another format off: %v", err)
	}
	if eff := s.Effective(time.Now()); eff.Formats != (Formats{ChatCompletions: true}) {
		t.Fatalf("in force: %+v", eff.Formats)
	}
	if err := s.Apply(on); !errors.Is(err, ErrSetByOrganisation) {
		t.Fatalf("switching the locked format on again: %v", err)
	}
}

// #646: without an organisation a person may add any program with tools; in
// one, only those that it lists, and none before it has said so.
func TestWhichProgramsThereMayBe(t *testing.T) {
	now := time.Now()
	alone := Combine(Settings{}, false, nil, now)
	silent := Combine(Settings{}, true, nil, now)
	old := Combine(Settings{}, true, &Org{ReceivedAt: now}, now)
	lists := Combine(Settings{}, true, &Org{ReceivedAt: now, AgentServers: []AgentServer{{Command: "npx", Args: []string{"-y", "notes@1.2.3"}}, {Command: "/opt/x"}}}, now)
	for _, c := range []struct {
		who     string
		in      Effective
		command string
		args    []string
		want    bool
	}{
		{"alone", alone, "anything", nil, true}, {"before it has answered", silent, "npx", nil, false}, {"an older Coordinator", old, "npx", nil, false},
		{"listed", lists, "npx", []string{"-y", "notes@1.2.3"}, true}, {"without arguments", lists, "/opt/x", []string{}, true},
		{"another argument", lists, "npx", []string{"-y", "notes"}, false}, {"one more", lists, "npx", []string{"-y", "notes@1.2.3", "x"}, false},
		{"another program", lists, "/tmp/npx", []string{"-y", "notes@1.2.3"}, false},
	} {
		if got := c.in.ServerAllowed(c.command, c.args); got != c.want {
			t.Errorf("%s: %v", c.who, got)
		}
	}
}
