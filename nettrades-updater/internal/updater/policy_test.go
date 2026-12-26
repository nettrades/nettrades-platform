package updater

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestVersions(t *testing.T) {
	order := []string{"0.9.9", "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-rc.2", "1.0.0-rc.10", "1.0.0", "1.0.1", "1.2.0", "1.10.0", "2.0.0"}
	for i, a := range order {
		for j, b := range order {
			v, err := ParseVersion(a)
			w, err2 := ParseVersion(b)
			if err != nil || err2 != nil {
				t.Fatal(err, err2)
			}
			if got := v.Compare(w); got != compareInts(i, j) {
				t.Errorf("%s and %s: %d", a, b, got)
			}
		}
	}
	for _, bad := range []string{"", "1.0", "v1.0.0", "1.0.0/..", "../1.0.0", "01.0.0", "1.0.0-", "1.0.0\n", "1.0.0-" + strings.Repeat("a", 80)} {
		if _, err := ParseVersion(bad); err == nil {
			t.Errorf("%q was accepted", bad)
		}
	}
}

func TestDecide(t *testing.T) {
	now := time.Date(2027, 3, 10, 2, 30, 0, 0, time.UTC)
	current, _ := ParseVersion("1.4.0")
	base := Manifest{Version: "1.5.0", MinFromVersion: "1.0.0", Channel: ChannelStable, Published: now.AddDate(0, 0, -8)}
	for name, c := range map[string]struct {
		change   func(*Policy, *Manifest)
		percent  int
		failures int
		install  bool
	}{
		"due":                        {nil, 100, 0, true},
		"off":                        {func(p *Policy, _ *Manifest) { p.Automatic = false }, 100, 0, false},
		"the same version":           {func(_ *Policy, m *Manifest) { m.Version = "1.4.0" }, 100, 0, false},
		"an older version":           {func(_ *Policy, m *Manifest) { m.Version = "1.3.9" }, 100, 0, false},
		"a step is missing":          {func(_ *Policy, m *Manifest) { m.MinFromVersion = "1.4.1" }, 100, 0, false},
		"early, not wanted":          {func(_ *Policy, m *Manifest) { m.Channel = ChannelEarly }, 100, 0, false},
		"early, wanted":              {func(p *Policy, m *Manifest) { p.Channel, m.Channel = ChannelEarly, ChannelEarly }, 100, 0, true},
		"put off":                    {func(p *Policy, _ *Manifest) { p.DeferDays = 9 }, 100, 0, false},
		"put off long enough":        {func(p *Policy, _ *Manifest) { p.DeferDays = 8 }, 100, 0, true},
		"security, put off 7 days":   {func(p *Policy, m *Manifest) { p.DeferDays, m.Security = 30, true }, 100, 0, true},
		"rollout paused":             {nil, 0, 0, false},
		"failed twice":               {nil, 100, 2, true},
		"failed three times":         {nil, 100, 3, false},
		"kept at another version":    {func(p *Policy, _ *Manifest) { p.Pin = "1.4.9" }, 100, 0, false},
		"kept at this version":       {func(p *Policy, _ *Manifest) { p.Pin, p.DeferDays = "1.5.0", 30 }, 0, 0, true},
		"kept at an older version":   {func(p *Policy, m *Manifest) { p.Pin, m.Version = "1.3.0", "1.3.0" }, 100, 0, false},
		"kept at it, but turned off": {func(p *Policy, _ *Manifest) { p.Pin, p.Automatic = "1.5.0", false }, 100, 0, false},
	} {
		p, m := DefaultPolicy(), base
		if c.change != nil {
			c.change(&p, &m)
		}
		if d := p.Decide(&m, current, now, "id", c.percent, c.failures, 0); d.Install != c.install || d.Reason == "" {
			t.Errorf("%s: %+v", name, d)
		}
	}
}

func TestTheRolloutReachesItsShare(t *testing.T) {
	const installations = 4000
	for _, percent := range []int{10, 50} {
		n := 0
		for i := range installations {
			if rolloutShare(strings.Repeat("x", i%7)+time.Duration(i).String(), "1.5.0") < percent {
				n++
			}
		}
		if share := 100 * n / installations; share < percent-4 || share > percent+4 {
			t.Errorf("%d%% reached %d%%", percent, share)
		}
	}
}

func TestTheWindow(t *testing.T) {
	at := func(clock string) time.Time {
		c, err := time.Parse("15:04", clock)
		if err != nil {
			t.Fatal(err)
		}
		return time.Date(2027, 3, 10, c.Hour(), c.Minute(), 0, 0, time.Local)
	}
	for _, c := range []struct {
		start, end, now string
		in              bool
	}{
		{"02:00", "04:00", "02:00", true}, {"02:00", "04:00", "03:59", true},
		{"02:00", "04:00", "04:00", false}, {"02:00", "04:00", "01:59", false},
		{"23:00", "01:00", "23:30", true}, {"23:00", "01:00", "00:30", true}, {"23:00", "01:00", "12:00", false},
	} {
		p := Policy{WindowStart: c.start, WindowEnd: c.end}
		if got := p.InWindow(at(c.now)); got != c.in {
			t.Errorf("%+v: %v", c, got)
		}
	}
}

func TestThePolicyFile(t *testing.T) {
	name := filepath.Join(t.TempDir(), "updater.json")
	if p, err := LoadPolicy(name); err != nil || p != DefaultPolicy() {
		t.Fatalf("without a file: %+v %v", p, err)
	}
	for content, ok := range map[string]bool{
		`{}`: true,
		`{"defer_days": 30, "channel": "early", "pin": "1.2.3"}`: true,
		`{"feed": "https://mirror.example/nettrades"}`:           true,
		`{"feed": "file:///srv/nettrades"}`:                      true,
		`{"feed": "http://mirror.example/nettrades"}`:            false,
		`{"feed": "https://name:word@mirror.example/"}`:          false,
		`{"feed": "file://server/share"}`:                        false,
		`{"defer_days": 31}`:                                     false,
		`{"gate_minutes": 0}`:                                    false,
		`{"defer_days": -1}`:                                     false,
		`{"channel": "nightly"}`:                                 false,
		`{"window_start": "2 am"}`:                               false,
		`{"window_start": "04:00"}`:                              false,
		`{"pin": "newest"}`:                                      false,
		`{"defer": 3}`:                                           false,
		`{`:                                                      false,
	} {
		if err := os.WriteFile(name, []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := LoadPolicy(name); (err == nil) != ok {
			t.Errorf("%s: %v", content, err)
		}
	}
}

func TestImageNames(t *testing.T) {
	d := "@sha256:" + strings.Repeat("a", 64)
	m := Manifest{Images: []string{"localhost:5000/api" + d, "prom/prometheus:v3" + d}}
	for image, has := range map[string]bool{
		"localhost:5000/api" + d:      true,
		"localhost:5000/api:1.0" + d:  true,
		"prom/prometheus" + d:         true,
		"other/prometheus:v3" + d:     false,
		"prom/prometheus:v3":          false,
		"prom/prometheus:v3" + d[:20]: false,
	} {
		if m.Has(image) != has {
			t.Errorf("%s: %v", image, !has)
		}
	}
}
