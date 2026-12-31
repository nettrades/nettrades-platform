package coordlink

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/x509"
	"errors"
	"net/http"
	"net/url"
	"path/filepath"
	"strconv"
	"sync/atomic"
	"testing"
	"time"
)

// installation is a Coordinator with this authority and number, and counts what
// it is sent.
func installation(t *testing.T, ca testCA, number string) (string, *atomic.Int32) {
	t.Helper()
	var uris []*url.URL
	if number != "" {
		u, err := url.Parse(inForcePrefix + number)
		if err != nil {
			t.Fatal(err)
		}
		uris = append(uris, u)
	}
	asked := &atomic.Int32{}
	cert := ca.serverCertInForce(t, uris, time.Now().Add(-time.Hour), time.Now().Add(time.Hour), "127.0.0.1")
	srv := tlsCoordinator(t, cert, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		asked.Add(1)
		_, _ = w.Write([]byte(`{"policy":{"operational_mode":"sovereign"}}`))
	}))
	return srv.URL, asked
}

// A NODE works with the installation that took over last, and never again with
// one from before it, also after it was started again (#669).
func TestANodeRefusesAnInstallationThatWasReplaced(t *testing.T) {
	ca := newTestCA(t)
	_, key, _ := ed25519.GenerateKey(rand.Reader)
	path := filepath.Join(t.TempDir(), "coordinator.json")
	e := Enrolment{NodeKey: "nd-0123456789abcdef", Audience: Audience, HeartbeatTokenSeconds: 60, CACert: AuthorityPEM(ca.cert)}

	// Each beat is the first of a NODE that has just started, at this address.
	beat := func(at string) error {
		t.Helper()
		if saved, err := LoadEnrolment(path); err == nil {
			e = saved
		}
		e.CoordinatorURL = at
		if err := SaveEnrolment(path, e); err != nil {
			t.Fatal(err)
		}
		e, err := LoadEnrolment(path)
		if err != nil {
			t.Fatal(err)
		}
		client, err := ClientFor(e.RememberIn(path), 5*time.Second)
		if err != nil {
			t.Fatal(err)
		}
		defer client.CloseIdleConnections()
		h := &Heartbeater{Enrolment: e, Key: key, Client: client, Body: func(context.Context) Beat { return Beat{} }}
		return h.Beat(context.Background())
	}
	highest := func() int64 {
		e, err := LoadEnrolment(path)
		if err != nil {
			t.Fatal(err)
		}
		return e.InForce
	}

	before, _ := installation(t, ca, "")
	old, oldAsked := installation(t, ca, "1800000000")
	now, _ := installation(t, ca, "1800500000")
	for _, step := range []struct {
		at      string
		highest int64
	}{{before, 0}, {old, 1800000000}, {old, 1800000000}, {now, 1800500000}, {now, 1800500000}} {
		if err := beat(step.at); err != nil {
			t.Fatal(err)
		}
		if got := highest(); got != step.highest {
			t.Fatalf("highest number %d, want %d", got, step.highest)
		}
	}
	asked := oldAsked.Load()
	for _, at := range []string{old, before} {
		if err := beat(at); !errors.Is(err, ErrReplaced) {
			t.Errorf("an installation that was replaced: %v", err)
		}
	}
	if oldAsked.Load() != asked || highest() != 1800500000 {
		t.Errorf("the replaced one was sent something, or changed the number to %d", highest())
	}
	if err := beat(now); err != nil {
		t.Errorf("the one in force: %v", err)
	}

	// The number counts only when the organisation's authority signed it.
	other, _ := installation(t, newTestCA(t), "1900000000")
	if err := beat(other); err == nil || errors.Is(err, ErrReplaced) || highest() != 1800500000 {
		t.Errorf("another authority: %v, highest %d", err, highest())
	}
}

// Two connections of one program, as the heartbeats and the list of models are,
// and an enrolment that changed meanwhile.
func TestTheHighestNumberIsKeptInTheFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "coordinator.json")
	e := Enrolment{CoordinatorURL: "https://127.0.0.1:8443", NodeKey: "nd-0123456789abcdef", Audience: Audience, HeartbeatTokenSeconds: 60}
	e.CACert = AuthorityPEM(newTestCA(t).cert)
	load := func() Enrolment {
		t.Helper()
		back, err := LoadEnrolment(path)
		if err != nil {
			t.Fatal(err)
		}
		return back
	}
	raise := func(f *inForce, n int64) { f.highest = n; f.save() }
	if err := SaveEnrolment(path, e); err != nil {
		t.Fatal(err)
	}
	beats, models := load().RememberIn(path).seen, load().RememberIn(path).seen
	raise(beats, 9)
	raise(models, 7)
	if got := load().InForce; got != 9 {
		t.Errorf("%d, want 9", got)
	}
	// It joined another organisation: the numbers of the first don't count.
	e.CACert = AuthorityPEM(newTestCA(t).cert)
	if err := SaveEnrolment(path, e); err != nil {
		t.Fatal(err)
	}
	raise(beats, 11)
	if got := load().InForce; got != 0 {
		t.Errorf("%d, want 0", got)
	}
}

func TestTheNumberIsReadFromTheCertificate(t *testing.T) {
	ca := newTestCA(t)
	for text, want := range map[string]int64{
		inForcePrefix + "12": 12, inForcePrefix + "0": 0, inForcePrefix + "-4": 0, inForcePrefix + "x": 0,
		inForcePrefix + strconv.FormatUint(1<<63, 10): 0, "urn:something:else:5": 0,
	} {
		u, err := url.Parse(text)
		if err != nil {
			t.Fatal(err)
		}
		cert := ca.serverCertInForce(t, []*url.URL{u}, time.Now().Add(-time.Hour), time.Now().Add(time.Hour), "127.0.0.1")
		leaf, err := x509.ParseCertificate(cert.Certificate[0])
		if err != nil {
			t.Fatal(err)
		}
		if got := inForceOf(leaf); got != want {
			t.Errorf("%s: %d, want %d", text, got, want)
		}
	}
}
