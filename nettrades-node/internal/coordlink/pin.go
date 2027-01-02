// =============================================================================
// FILE: nettrades-node/internal/coordlink/pin.go
// PURPOSE:
//
//	TLS to the Coordinator, trusting only the Coordinator's own NODE
//	certificate authority (issue #192; the Coordinator side is
//	src/core/node_tls.py).
//
//	The Coordinator hands out a join token, "nte2.<token>.<authority>": the
//	enrolment token and its NODE authority's certificate (DER, base64url
//	without padding). The NODE keeps the authority in its enrolment file.
//	Every connection, enrolment included, uses Go's standard certificate
//	check with that authority as the only trusted root, for the address the
//	NODE dialled. The operating system's trusted authorities play no part,
//	so a certificate from any public authority, or a proxy that intercepts
//	TLS, is refused. The check runs during the handshake, before any
//	request (and so before the enrolment token) is sent.
//
//	The clients never use a proxy from the environment and never follow
//	redirects: requests go to the address the operator gave, or nowhere.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package coordlink

import (
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/pem"
	"errors"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"
)

// joinPrefix marks a join token that carries the authority's certificate.
const joinPrefix = "nte2"

var authorityB64RE = regexp.MustCompile(`^[A-Za-z0-9_-]+$`)

// ParseJoinToken splits a join token into the enrolment token and the
// Coordinator's NODE authority.
func ParseJoinToken(s string) (token string, ca *x509.Certificate, err error) {
	parts := strings.Split(strings.TrimSpace(s), ".")
	if len(parts) != 3 || parts[0] != joinPrefix || parts[1] == "" {
		return "", nil, errors.New("coordlink: not a NETTRADES join token (nte2.<token>.<authority>)")
	}
	if !authorityB64RE.MatchString(parts[2]) {
		return "", nil, errors.New("coordlink: the join token's authority is malformed")
	}
	der, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil {
		return "", nil, errors.New("coordlink: the join token's authority is malformed")
	}
	if ca, err = parseAuthority(der); err != nil {
		return "", nil, err
	}
	return parts[1], ca, nil
}

// parseAuthority parses a DER certificate and checks it is an authority.
func parseAuthority(der []byte) (*x509.Certificate, error) {
	ca, err := x509.ParseCertificate(der)
	if err != nil {
		return nil, errors.New("coordlink: the Coordinator's authority is not a valid certificate")
	}
	if err := checkAuthority(ca); err != nil {
		return nil, err
	}
	return ca, nil
}

func checkAuthority(ca *x509.Certificate) error {
	if ca == nil {
		return errors.New("coordlink: no Coordinator authority")
	}
	if !ca.BasicConstraintsValid || !ca.IsCA {
		return errors.New("coordlink: the Coordinator's authority certificate is not a certificate authority")
	}
	return nil
}

// AuthorityPEM is the authority as the enrolment file keeps it.
func AuthorityPEM(ca *x509.Certificate) string {
	return string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: ca.Raw}))
}

// authorityFromPEM reads the authority back from the enrolment file.
func authorityFromPEM(s string) (*x509.Certificate, error) {
	b, rest := pem.Decode([]byte(s))
	if b == nil || b.Type != "CERTIFICATE" || len(strings.TrimSpace(string(rest))) != 0 {
		return nil, errors.New("coordlink: the saved Coordinator authority is not one PEM certificate")
	}
	return parseAuthority(b.Bytes)
}

// Pin is the authority's fingerprint, "sha256:<hex>" of its public key: the
// same as the Coordinator's ca_pin, for people to compare.
func Pin(ca *x509.Certificate) string {
	sum := sha256.Sum256(ca.RawSubjectPublicKeyInfo)
	return "sha256:" + hex.EncodeToString(sum[:])
}

// PinnedClient is an HTTPS client for the Coordinator at host (a name or
// IP address, without port) that trusts only the authority ca.
func PinnedClient(host string, ca *x509.Certificate, timeout time.Duration) (*http.Client, error) {
	if err := checkAuthority(ca); err != nil {
		return nil, err
	}
	if host == "" {
		return nil, errors.New("coordlink: no Coordinator host")
	}
	roots := x509.NewCertPool()
	roots.AddCert(ca)
	tr := &http.Transport{
		Proxy:       nil, // never through a proxy from the environment
		DialContext: dialCoordinator,
		TLSClientConfig: &tls.Config{
			// Both ends are NETTRADES code: TLS 1.3 only.
			MinVersion: tls.VersionTLS13,
			// The standard check, with the Coordinator's authority as the
			// only root, for the address dialled. ServerName is set for an
			// IP address too: crypto/tls then checks the certificate's IP
			// addresses (and sends no server name, as TLS requires).
			RootCAs:    roots,
			ServerName: host,
		},
		ForceAttemptHTTP2:   true,
		TLSHandshakeTimeout: 10 * time.Second,
		MaxIdleConns:        2,
		IdleConnTimeout:     90 * time.Second,
	}
	return &http.Client{Transport: tr, Timeout: timeout, CheckRedirect: noRedirects}, nil
}

// plainClient is for http to this computer only (CheckCoordinatorURL).
func plainClient(timeout time.Duration) *http.Client {
	return &http.Client{
		Transport:     &http.Transport{Proxy: nil},
		Timeout:       timeout,
		CheckRedirect: noRedirects,
	}
}

func noRedirects(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }

// clientFor picks the client for a Coordinator address: TLS trusting only
// the Coordinator's authority for https (the authority is required), plain
// for http to this computer.
func clientFor(base string, ca *x509.Certificate, timeout time.Duration) (*http.Client, error) {
	if strings.HasPrefix(base, "https://") {
		if ca == nil {
			return nil, errors.New("coordlink: an https Coordinator needs its authority: enrol with the join token (nte2.…) the Coordinator gave")
		}
		u, err := url.Parse(base)
		if err != nil {
			return nil, err
		}
		return PinnedClient(u.Hostname(), ca, timeout)
	}
	return plainClient(timeout), nil
}

// ClientFor is the client heartbeats use for an enrolment.
func ClientFor(e Enrolment, timeout time.Duration) (*http.Client, error) {
	var ca *x509.Certificate
	if e.CACert != "" {
		var err error
		if ca, err = e.Authority(); err != nil {
			return nil, err
		}
	}
	client, err := clientFor(e.CoordinatorURL, ca, timeout)
	if err != nil {
		return nil, err
	}
	if tr, ok := client.Transport.(*http.Transport); ok && tr.TLSClientConfig != nil {
		seen := e.seen
		if seen == nil {
			seen = &inForce{highest: e.InForce}
		}
		// After the standard check, so the number is the authority's.
		tr.TLSClientConfig.VerifyConnection = seen.check
	}
	return client, nil
}
