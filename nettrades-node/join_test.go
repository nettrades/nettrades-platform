package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"math/big"
	"net"
	"net/http/httptest"
	"net/netip"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// ownAddress is this computer's address in its network, or that of the
// computer itself when it is in none.
func ownAddress(t *testing.T) netip.Addr {
	t.Helper()
	all, err := net.InterfaceAddrs()
	if err != nil {
		t.Fatal(err)
	}
	for _, a := range all {
		if p, err := netip.ParsePrefix(a.String()); err == nil && p.Addr().Is4() && p.Addr().IsPrivate() {
			return p.Addr()
		}
	}
	return netip.MustParseAddr("127.0.0.1")
}

// Joining in one building, as a person does it: with the join token, over
// HTTPS with the Coordinator's own authority, at an address of the network and
// without WireGuard (#101). On every system, macOS among them.
func TestANodeJoinsInTheSameNetwork(t *testing.T) {
	address := ownAddress(t)
	t.Logf("the Coordinator is at %s", address)
	now := time.Now()
	sign := func(c, by *x509.Certificate, public *ecdsa.PublicKey, key *ecdsa.PrivateKey) []byte {
		c.NotBefore, c.NotAfter = now.Add(-time.Hour), now.Add(time.Hour)
		der, err := x509.CreateCertificate(rand.Reader, c, by, public, key)
		if err != nil {
			t.Fatal(err)
		}
		return der
	}
	newKey := func() *ecdsa.PrivateKey {
		k, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
		if err != nil {
			t.Fatal(err)
		}
		return k
	}
	// As scripts/init-node-tls.sh makes them.
	caKey, key := newKey(), newKey()
	ca := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "test NODE CA"}, IsCA: true,
		BasicConstraintsValid: true, MaxPathLenZero: true, KeyUsage: x509.KeyUsageCertSign}
	authority := sign(ca, ca, &caKey.PublicKey, caKey)
	signed, err := x509.ParseCertificate(authority)
	if err != nil {
		t.Fatal(err)
	}
	server := sign(&x509.Certificate{SerialNumber: big.NewInt(2), Subject: pkix.Name{CommonName: "NETTRADES Coordinator"},
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		IPAddresses: []net.IP{address.AsSlice()}}, signed, &key.PublicKey, caKey)

	var beats atomic.Int32
	plain := fakeCoordinator(t, "tok", &beats)
	listen, err := net.Listen("tcp", netip.AddrPortFrom(address, 0).String())
	if err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewUnstartedServer(plain.Config.Handler)
	srv.Listener.Close()
	srv.Listener = listen
	srv.TLS = &tls.Config{Certificates: []tls.Certificate{{Certificate: [][]byte{server, authority}, PrivateKey: key}}}
	srv.StartTLS()
	defer srv.Close()

	dir := t.TempDir()
	token := "nte2.tok." + base64.RawURLEncoding.EncodeToString(authority)
	e, err := enrol(t.Context(), enrolOptions{Coordinator: srv.URL, TokenFile: "-", DataDir: dir, Hostname: "mac"}, strings.NewReader(token))
	if err != nil {
		t.Fatal(err)
	}
	if e.NodeKey != "nd-00000000000000aa" {
		t.Errorf("joined as %q", e.NodeKey)
	}
	l, err := coordinatorLink(dir, func(context.Context) gpu.Result { return gpu.Result{} }, nil)
	if err != nil || l == nil {
		t.Fatalf("no link: %v", err)
	}
	if err := l.Beat(t.Context()); err != nil {
		t.Fatal(err)
	}
	if s := l.Status(); beats.Load() != 1 || s.LastOK.IsZero() || s.LastError != "" {
		t.Errorf("after a heartbeat: %d, %+v", beats.Load(), s)
	}
}
