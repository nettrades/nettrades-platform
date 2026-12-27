package updater

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"hash/fnv"
	"io/fs"
	"maps"
	"net/url"
	"os"
	"path"
	"slices"
	"time"
)

// Channels of releases.
const (
	ChannelStable = "stable"
	ChannelEarly  = "early"

	// DefaultFeed is where releases are published. An organisation can name
	// its own copy instead; the signature is what is trusted, not the place.
	DefaultFeed = "https://github.com/nettrades/nettrades-platform/releases"

	maxDefer         = 30
	maxDeferSecurity = 7
	// After this many failures of one version the updater waits for the next
	// version, or for a person.
	maxFailures = 3
)

// Policy is what the organisation decided about updates. Every field has a
// default, so an installation works without the file.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
type Policy struct {
	Automatic   bool   `json:"automatic"`
	Channel     string `json:"channel"`
	WindowStart string `json:"window_start"` // local time, 02:00
	WindowEnd   string `json:"window_end"`
	DeferDays   int    `json:"defer_days"`
	// Pin keeps the Coordinator at one version: it goes there and no further.
	Pin  string `json:"pin,omitempty"`
	Feed string `json:"feed"`
	// GateMinutes is how long a started version has until it is healthy. A
	// large model on a slow disk needs its time.
	GateMinutes int `json:"gate_minutes"`
}

// DefaultPolicy is ADR-041's: automatic, stable, between 02:00 and 04:00.
func DefaultPolicy() Policy {
	return Policy{Automatic: true, Channel: ChannelStable, WindowStart: "02:00", WindowEnd: "04:00", Feed: DefaultFeed, GateMinutes: 15}
}

// LoadPolicy reads the policy file. A file that isn't understood is an error
// and not the default: someone wanted something else than the default.
func LoadPolicy(path string) (Policy, error) {
	p := DefaultPolicy()
	raw, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return p, nil
	}
	if err != nil {
		return p, err
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&p); err != nil {
		return p, fmt.Errorf("%s: %w", path, err)
	}
	if err := p.validate(); err != nil {
		return p, fmt.Errorf("%s: %w", path, err)
	}
	return p, nil
}

// FixedBy names the settings that the policy file has. Without a file there
// are none.
func FixedBy(path string) ([]string, error) {
	raw, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var all map[string]json.RawMessage
	if err := json.Unmarshal(raw, &all); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return slices.Sorted(maps.Keys(all)), nil
}

func (p Policy) validate() error {
	if p.Channel != ChannelStable && p.Channel != ChannelEarly {
		return fmt.Errorf("channel must be %q or %q", ChannelStable, ChannelEarly)
	}
	start, err := clock(p.WindowStart)
	if err != nil {
		return fmt.Errorf("window_start: %w", err)
	}
	end, err := clock(p.WindowEnd)
	if err != nil {
		return fmt.Errorf("window_end: %w", err)
	}
	if start == end {
		return errors.New("window_start and window_end are the same time")
	}
	if p.DeferDays < 0 || p.DeferDays > maxDefer {
		return fmt.Errorf("defer_days must be 0 to %d", maxDefer)
	}
	if p.GateMinutes < 1 || p.GateMinutes > 120 {
		return errors.New("gate_minutes must be 1 to 120")
	}
	if p.Pin != "" {
		if _, err := ParseVersion(p.Pin); err != nil {
			return fmt.Errorf("pin: %w", err)
		}
	}
	u, err := url.Parse(p.Feed)
	switch {
	case err != nil:
		return errors.New("feed is not an address")
	case u.Scheme == "https" && u.Host != "" && u.User == nil:
	case u.Scheme == "file" && u.Host == "" && path.IsAbs(u.Path):
	default:
		return errors.New("feed must start with https:// or file:///, without a password in it")
	}
	return nil
}

func clock(s string) (time.Duration, error) {
	t, err := time.Parse("15:04", s)
	if err != nil {
		return 0, errors.New("must be a time such as 02:00")
	}
	return time.Duration(t.Hour())*time.Hour + time.Duration(t.Minute())*time.Minute, nil
}

// InWindow reports whether now, in local time, lies in the window. A window
// may go past midnight.
func (p Policy) InWindow(now time.Time) bool {
	start, err1 := clock(p.WindowStart)
	end, err2 := clock(p.WindowEnd)
	if err1 != nil || err2 != nil {
		return false
	}
	t := time.Duration(now.Hour())*time.Hour + time.Duration(now.Minute())*time.Minute
	if start < end {
		return t >= start && t < end
	}
	return t >= start || t < end
}

// Open reports whether this installation may start an update now. The
// installations begin up to 20 minutes after their window opens, each at its
// own moment, so that they don't all ask at 02:00.
func (p Policy) Open(now time.Time, installation string) bool {
	start, err1 := clock(p.WindowStart)
	end, err2 := clock(p.WindowEnd)
	if err1 != nil || err2 != nil {
		return false
	}
	length := (end - start + 24*time.Hour) % (24 * time.Hour)
	h := fnv.New32a()
	_, _ = h.Write([]byte("window " + installation))
	wait := min(20*time.Minute, length/2) * time.Duration(h.Sum32()%256) / 256
	return p.InWindow(now) && p.InWindow(now.Add(-wait))
}

// Decision says whether a release is installed by itself, and why not.
type Decision struct {
	Install bool
	Reason  string
}

// Decide applies the policy to a release that has been checked already.
// percent is the share of installations that get the release now; failures is
// how often this version failed here; approved is the major version that an
// administrator agreed to, or 0. The window is not looked at: it says when,
// not whether.
func (p Policy) Decide(m *Manifest, current Version, now time.Time, installation string, percent, failures, approved int) Decision {
	v, _ := ParseVersion(m.Version)
	if err := Suitable(m, current); err != nil {
		return Decision{Reason: err.Error()}
	}
	if !p.Automatic {
		return Decision{Reason: "automatic updates are off"}
	}
	if m.Channel == ChannelEarly && p.Channel != ChannelEarly {
		return Decision{Reason: "it is in the early channel"}
	}
	if failures >= maxFailures {
		return Decision{Reason: fmt.Sprintf("it failed %d times here; waiting for the next version", failures)}
	}
	if p.Pin != "" {
		pin, err := ParseVersion(p.Pin)
		if err != nil || pin.Compare(v) != 0 {
			return Decision{Reason: "this Coordinator is kept at version " + p.Pin}
		}
		return Decision{Install: true, Reason: "it is the version this Coordinator is kept at"}
	}
	if v.Major() > current.Major() {
		// Something may work differently, so a person decides. Whoever did
		// so doesn't want to wait for the delay or the rollout, unless the
		// rollout was stopped.
		switch {
		case approved != v.Major():
			return Decision{Reason: "it is a new major version, which an administrator approves first"}
		case percent == 0:
			return Decision{Reason: "NETTRADES has paused it"}
		}
		return Decision{Install: true, Reason: "an administrator approved it"}
	}
	days := p.DeferDays
	if m.Security && days > maxDeferSecurity {
		days = maxDeferSecurity
	}
	if due := m.Published.AddDate(0, 0, days); now.Before(due) {
		return Decision{Reason: "put off until " + due.Local().Format("2006-01-02 15:04")}
	}
	if share := rolloutShare(installation, m.Version); share >= percent {
		return Decision{Reason: fmt.Sprintf("it reaches %d%% of installations so far, and this one comes later", percent)}
	}
	return Decision{Install: true, Reason: "it is due"}
}

// Suitable reports why a release can't be installed over the current version,
// whoever asks for it. There is no way back to an older version here: the
// rollback of a failed update is something else.
func Suitable(m *Manifest, current Version) error {
	v, err := ParseVersion(m.Version)
	if err != nil {
		return err
	}
	from, err := ParseVersion(m.MinFromVersion)
	if err != nil {
		return err
	}
	switch c := v.Compare(current); {
	case c == 0:
		return errors.New("it is installed already")
	case c < 0:
		return errors.New("it is older than the installed version")
	}
	if current.Compare(from) < 0 {
		return fmt.Errorf("it needs version %s or later first", m.MinFromVersion)
	}
	return nil
}

// rolloutShare is this installation's fixed place, 0 to 99, in the rollout of
// one version. Another version gives another place, so it isn't always the
// same installations that go first.
func rolloutShare(installation, version string) int {
	h := fnv.New32a()
	_, _ = h.Write([]byte(installation + "\n" + version))
	return int(h.Sum32() % 100)
}
