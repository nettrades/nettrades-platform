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
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"math/big"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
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
}

// joinToken is the join token the Coordinator would hand out with tok.
func (ca testCA) joinToken(tok string) string {
	return "nte2." + tok + "." + base64.RawURLEncoding.EncodeToString(ca.cert.Raw)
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
	return testCA{cert, key}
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
	return ca.serverCertInForce(t, nil, notBefore, notAfter, ips...)
}

// serverCertInForce is serverCertValid with addresses that name nothing on a
// network, such as the number of the installation.
func (ca testCA) serverCertInForce(t *testing.T, uris []*url.URL, notBefore, notAfter time.Time, ips ...string) tls.Certificate {
	t.Helper()
	key, _ := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	tmpl := &x509.Certificate{
		SerialNumber: big.NewInt(2),
		Subject:      pkix.Name{CommonName: "NETTRADES Coordinator"},
		NotBefore:    notBefore,
		NotAfter:     notAfter,
		KeyUsage:     x509.KeyUsageDigitalSignature,
		ExtKeyUsage:  []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		URIs:         uris,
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
	ca := newTestCA(t)
	joined := ca.joinToken("tok-EN_abc123")
	tok, got, err := ParseJoinToken(joined)
	if err != nil || tok != "tok-EN_abc123" || !got.Equal(ca.cert) {
		t.Fatalf("got %q %v %v", tok, got, err)
	}
	b64 := strings.SplitN(joined, ".", 3)[2]
	// A server certificate is not an authority.
	leaf, _ := x509.ParseCertificate(ca.serverCert(t, "127.0.0.1").Certificate[0])
	notCA := "nte2.tok." + base64.RawURLEncoding.EncodeToString(leaf.Raw)
	for _, bad := range []string{"tok", "nte2.tok", "nte1.tok." + b64, "nte2.tok.zz", "nte2.tok." + b64[:len(b64)-8],
		"nte2.." + b64, "nte2.a.b." + b64, "nte2.tok." + b64 + "=", notCA} {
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
	c, err := PinnedClient("127.0.0.1", ca.cert, 5*time.Second)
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
	if _, err := c.Get(impostor.URL); err == nil || !strings.Contains(err.Error(), "unknown authority") {
		t.Errorf("another authority was accepted (err %v)", err)
	}

	// The right authority, but a certificate for another address.
	wrongName := tlsCoordinator(t, ca.serverCert(t, "10.9.9.9"), ok)
	if _, err := c.Get(wrongName.URL); err == nil {
		t.Error("a certificate for another address was accepted")
	}

	// The authority comes from the join token, not from the server: a
	// chain without it is still checked, and accepted.
	leafOnly := ca.serverCert(t, "127.0.0.1")
	leafOnly.Certificate = leafOnly.Certificate[:1]
	bare := tlsCoordinator(t, leafOnly, ok)
	if resp, err := c.Get(bare.URL); err != nil {
		t.Errorf("a chain without the authority was refused: %v", err)
	} else {
		resp.Body.Close()
	}

	if _, err := PinnedClient("127.0.0.1", nil, time.Second); err == nil {
		t.Error("no authority was accepted")
	}
	leaf, _ := x509.ParseCertificate(ca.serverCert(t, "127.0.0.1").Certificate[0])
	if _, err := PinnedClient("127.0.0.1", leaf, time.Second); err == nil {
		t.Error("a certificate that is not an authority was accepted")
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
	if _, err := Enrol(context.Background(), impostor.URL, "secret-token", ca.cert, "rig", pub); err == nil {
		t.Fatal("enrolled with an impostor")
	}
	if got.Load() != 0 {
		t.Fatal("the impostor received a request")
	}
}

func TestEnrolOverPinnedTLSKeepsTheAuthority(t *testing.T) {
	ca := newTestCA(t)
	pub, _, _ := ed25519.GenerateKey(rand.Reader)
	srv := tlsCoordinator(t, ca.serverCert(t, "127.0.0.1"), http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(201)
		_ = json.NewEncoder(w).Encode(map[string]any{"node_key": "nd-0123456789abcdef", "endpoint": "127.0.0.1", "audience": Audience, "heartbeat_token_seconds": 60})
	}))
	e, err := Enrol(context.Background(), srv.URL, "tok", ca.cert, "rig", pub)
	if err != nil {
		t.Fatal(err)
	}
	if got, err := e.Authority(); err != nil || !got.Equal(ca.cert) {
		t.Fatalf("authority not kept: %v %v", got, err)
	}
	path := filepath.Join(t.TempDir(), "coordinator.json")
	if err := SaveEnrolment(path, e); err != nil {
		t.Fatal(err)
	}
	back, err := LoadEnrolment(path)
	if err != nil || back.CACert != e.CACert {
		t.Fatalf("reloaded %+v, %v", back, err)
	}
	// Heartbeats trust the same authority.
	c, err := ClientFor(back, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := c.Post(srv.URL+"/nodes/heartbeat", "application/json", strings.NewReader("{}")); err != nil {
		t.Fatalf("heartbeat client refused the pinned Coordinator: %v", err)
	}
}

// https without the authority is never used: not at enrolment, not from a
// saved file.
func TestHTTPSNeedsTheAuthority(t *testing.T) {
	pub, _, _ := ed25519.GenerateKey(rand.Reader)
	if _, err := Enrol(context.Background(), "https://127.0.0.1:1", "tok", nil, "rig", pub); err == nil || !strings.Contains(err.Error(), "join token") {
		t.Errorf("https enrolment without the authority: %v", err)
	}
	e := Enrolment{CoordinatorURL: "https://c.example.com", NodeKey: "nd-0123456789abcdef", Audience: Audience, HeartbeatTokenSeconds: 60}
	if err := e.check(); err == nil {
		t.Error("a saved https enrolment without the authority was accepted")
	}
	e.CACert = "not a certificate"
	if err := e.check(); err == nil {
		t.Error("a saved https enrolment with a broken authority was accepted")
	}
	e.CACert = AuthorityPEM(newTestCA(t).cert)
	if err := e.check(); err != nil {
		t.Error(err)
	}
	// Plain http to this computer needs no authority.
	e.CoordinatorURL, e.CACert = "http://127.0.0.1:8000", ""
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
	c, _ := PinnedClient("127.0.0.1", ca.cert, time.Second)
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
	c, err := PinnedClient("127.0.0.1", ca.cert, 5*time.Second)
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

// Pin is the same fingerprint the Coordinator shows as ca_pin: the SHA-256
// of the authority's public key.
func TestPinIsTheAuthorityKeyHash(t *testing.T) {
	ca := newTestCA(t)
	sum := sha256.Sum256(ca.cert.RawSubjectPublicKeyInfo)
	if got, want := Pin(ca.cert), "sha256:"+hex.EncodeToString(sum[:]); got != want {
		t.Fatalf("Pin = %q, want %q", got, want)
	}
}
