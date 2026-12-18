package coordlink

import (
	"context"
	"crypto/ecdsa"
	"crypto/ed25519"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/hex"
	"encoding/json"
	"math/big"
	"net"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// testCA is a NODE certificate authority as node_tls.py makes it.
type testCA struct {
	cert *x509.Certificate
	key  *ecdsa.PrivateKey
	pin  string
}

func newTestCA(t *testing.T) testCA {
	t.Helper()
	key, _ := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	tmpl := &x509.Certificate{
		SerialNumber:          big.NewInt(1),
		Subject:               pkix.Name{CommonName: "test NODE CA"},
		NotBefore:             time.Now().Add(-time.Hour),
		NotAfter:              time.Now().Add(time.Hour),
		IsCA:                  true,
		BasicConstraintsValid: true,
		MaxPathLenZero:        true,
		KeyUsage:              x509.KeyUsageCertSign,
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	cert, _ := x509.ParseCertificate(der)
	sum := sha256.Sum256(cert.RawSubjectPublicKeyInfo)
	return testCA{cert, key, "sha256:" + hex.EncodeToString(sum[:])}
}

// serverCert issues a server certificate for ips and returns it with the
// authority appended, as server.crt holds it.
func (ca testCA) serverCert(t *testing.T, ips ...string) tls.Certificate {
	t.Helper()
	return ca.serverCertValid(t, time.Now().Add(-time.Hour), time.Now().Add(time.Hour), ips...)
}

// serverCertValid is serverCert with the given validity period.
func (ca testCA) serverCertValid(t *testing.T, notBefore, notAfter time.Time, ips ...string) tls.Certificate {
	t.Helper()
	key, _ := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	tmpl := &x509.Certificate{
		SerialNumber: big.NewInt(2),
		Subject:      pkix.Name{CommonName: "NETTRADES Coordinator"},
		NotBefore:    notBefore,
		NotAfter:     notAfter,
		KeyUsage:     x509.KeyUsageDigitalSignature,
		ExtKeyUsage:  []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
	}
	for _, ip := range ips {
		tmpl.IPAddresses = append(tmpl.IPAddresses, net.ParseIP(ip))
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, ca.cert, &key.PublicKey, ca.key)
	if err != nil {
		t.Fatal(err)
	}
	return tls.Certificate{Certificate: [][]byte{der, ca.cert.Raw}, PrivateKey: key}
}

// tlsCoordinator serves h over TLS with cert on 127.0.0.1.
func tlsCoordinator(t *testing.T, cert tls.Certificate, h http.Handler) *httptest.Server {
	t.Helper()
	srv := httptest.NewUnstartedServer(h)
	srv.TLS = &tls.Config{Certificates: []tls.Certificate{cert}}
	srv.StartTLS()
	t.Cleanup(srv.Close)
	return srv
}

func TestParseJoinToken(t *testing.T) {
	pin := "sha256:" + strings.Repeat("ab", 32)
	tok, got, err := ParseJoinToken("nte1.tok-EN_abc123." + strings.Repeat("ab", 32))
	if err != nil || tok != "tok-EN_abc123" || got != pin {
		t.Fatalf("got %q %q %v", tok, got, err)
	}
	for _, bad := range []string{"tok", "nte1.tok", "nte2.tok." + strings.Repeat("ab", 32), "nte1.tok.zz", "nte1.." + strings.Repeat("ab", 32), "nte1.a.b." + strings.Repeat("ab", 32)} {
		if _, _, err := ParseJoinToken(bad); err == nil {
			t.Errorf("%q was accepted", bad)
		}
	}
}

func TestPinnedClientChecksTheAuthority(t *testing.T) {
	ca := newTestCA(t)
	other := newTestCA(t)
	ok := http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(204) })

	good := tlsCoordinator(t, ca.serverCert(t, "127.0.0.1"), ok)
	c, err := PinnedClient("127.0.0.1", ca.pin, 5*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	resp, err := c.Get(good.URL)
	if err != nil {
		t.Fatalf("right authority refused: %v", err)
	}
	resp.Body.Close()

	// A Coordinator with a certificate from another authority, even one
	// with the right address, is refused.
	impostor := tlsCoordinator(t, other.serverCert(t, "127.0.0.1"), ok)
	if _, err := c.Get(impostor.URL); err == nil || !strings.Contains(err.Error(), "pin") {
		t.Errorf("another authority was accepted (err %v)", err)
	}

	// The right authority, but a certificate for another address.
	wrongName := tlsCoordinator(t, ca.serverCert(t, "10.9.9.9"), ok)
	if _, err := c.Get(wrongName.URL); err == nil {
		t.Error("a certificate for another address was accepted")
	}

	// A chain without the authority in it cannot be checked, so is refused.
	leafOnly := ca.serverCert(t, "127.0.0.1")
	leafOnly.Certificate = leafOnly.Certificate[:1]
	bare := tlsCoordinator(t, leafOnly, ok)
	if _, err := c.Get(bare.URL); err == nil {
		t.Error("a chain without the authority was accepted")
	}

	if _, err := PinnedClient("127.0.0.1", "sha256:xyz", time.Second); err == nil {
		t.Error("a malformed pin was accepted")
	}
}

// The pin is checked before the token is sent: an impostor never sees it.
func TestEnrolNeverSendsTheTokenToAnImpostor(t *testing.T) {
	ca := newTestCA(t)
	other := newTestCA(t)
	var got atomic.Int32
	h := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got.Add(1)
		w.WriteHeader(500)
	})
	impostor := tlsCoordinator(t, other.serverCert(t, "127.0.0.1"), h)
	pub, _, _ := ed25519.GenerateKey(rand.Reader)
	if _, err := Enrol(context.Background(), impostor.URL, "secret-token", ca.pin, "rig", pub); err == nil {
		t.Fatal("enrolled with an impostor")
	}
	if got.Load() != 0 {
		t.Fatal("the impostor received a request")
	}
}

func TestEnrolOverPinnedTLSKeepsThePin(t *testing.T) {
	ca := newTestCA(t)
	pub, _, _ := ed25519.GenerateKey(rand.Reader)
	srv := tlsCoordinator(t, ca.serverCert(t, "127.0.0.1"), http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(201)
		_ = json.NewEncoder(w).Encode(map[string]any{"node_key": "nd-0123456789abcdef", "endpoint": "127.0.0.1", "audience": Audience, "heartbeat_token_seconds": 60})
	}))
	e, err := Enrol(context.Background(), srv.URL, "tok", ca.pin, "rig", pub)
	if err != nil {
		t.Fatal(err)
	}
	if e.CAPin != ca.pin {
		t.Fatalf("pin not kept: %q", e.CAPin)
	}
	path := filepath.Join(t.TempDir(), "coordinator.json")
	if err := SaveEnrolment(path, e); err != nil {
		t.Fatal(err)
	}
	back, err := LoadEnrolment(path)
	if err != nil || back.CAPin != ca.pin {
		t.Fatalf("reloaded %+v, %v", back, err)
	}
	// Heartbeats use the same pin.
	c, err := ClientFor(back, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := c.Post(srv.URL+"/nodes/heartbeat", "application/json", strings.NewReader("{}")); err != nil {
		t.Fatalf("heartbeat client refused the pinned Coordinator: %v", err)
	}
}

// https without a pin is never used: not at enrolment, not from a saved file.
func TestHTTPSNeedsAPin(t *testing.T) {
	pub, _, _ := ed25519.GenerateKey(rand.Reader)
	if _, err := Enrol(context.Background(), "https://127.0.0.1:1", "tok", "", "rig", pub); err == nil || !strings.Contains(err.Error(), "join token") {
		t.Errorf("https enrolment without a pin: %v", err)
	}
	e := Enrolment{CoordinatorURL: "https://c.example.com", NodeKey: "nd-0123456789abcdef", Audience: Audience, HeartbeatTokenSeconds: 60}
	if err := e.check(); err == nil {
		t.Error("a saved https enrolment without a pin was accepted")
	}
	e.CAPin = "sha256:" + strings.Repeat("0", 64)
	if err := e.check(); err != nil {
		t.Error(err)
	}
	// Plain http to this computer needs no pin.
	e.CoordinatorURL, e.CAPin = "http://127.0.0.1:8000", ""
	if err := e.check(); err != nil {
		t.Error(err)
	}
}

// Redirects are not followed: the request would go somewhere the operator
// did not choose.
func TestClientsDoNotFollowRedirects(t *testing.T) {
	ca := newTestCA(t)
	srv := tlsCoordinator(t, ca.serverCert(t, "127.0.0.1"), http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "https://127.0.0.1:1/elsewhere", http.StatusTemporaryRedirect)
	}))
	c, _ := PinnedClient("127.0.0.1", ca.pin, time.Second)
	resp, err := c.Get(srv.URL)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusTemporaryRedirect {
		t.Errorf("redirect followed: %d", resp.StatusCode)
	}
}

// An expired certificate, even from the pinned authority, is refused, and so
// is a Coordinator that offers nothing newer than TLS 1.2: both ends are
// NETTRADES code, so the link uses TLS 1.3 only.
func TestPinnedClientRefusesExpiredCertificatesAndOldTLS(t *testing.T) {
	ca := newTestCA(t)
	ok := http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(204) })
	c, err := PinnedClient("127.0.0.1", ca.pin, 5*time.Second)
	if err != nil {
		t.Fatal(err)
	}

	expired := tlsCoordinator(t, ca.serverCertValid(t, time.Now().Add(-48*time.Hour), time.Now().Add(-24*time.Hour), "127.0.0.1"), ok)
	if _, err := c.Get(expired.URL); err == nil {
		t.Error("an expired certificate was accepted")
	}

	old := httptest.NewUnstartedServer(ok)
	old.TLS = &tls.Config{
		Certificates: []tls.Certificate{ca.serverCert(t, "127.0.0.1")},
		MaxVersion:   tls.VersionTLS12,
	}
	old.StartTLS()
	t.Cleanup(old.Close)
	if _, err := c.Get(old.URL); err == nil {
		t.Error("a TLS 1.2 Coordinator was accepted")
	}
}
