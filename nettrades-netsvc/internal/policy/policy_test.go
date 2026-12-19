package policy

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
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
