// =============================================================================
// FILE: nettrades-netsvc/internal/coordlink/pin.go
// PURPOSE:
//
//	TLS to the Coordinator with its NODE certificate authority pinned
//	(issue #192; the Coordinator side is src/core/node_tls.py).
//
//	The Coordinator hands out a join token, "nte1.<token>.<64 hex>": the
//	enrolment token and the SHA-256 of its NODE authority's public key
//	("sha256:<hex>", the same as kubeadm's discovery hash). On every
//	connection, enrolment included, the NODE looks in the certificates the
//	server sent for an authority with that key, and checks the server
//	certificate against that authority only, for the address it dialled.
//	The operating system's trusted authorities play no part, so a
//	certificate from any public authority, or a proxy that intercepts TLS,
//	is refused. The check runs during the handshake, before any request
//	(and so before the enrolment token) is sent.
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
	"crypto/subtle"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"
)

const joinPrefix = "nte1"

var pinRE = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)

// ParseJoinToken splits a join token into the enrolment token and the pin.
func ParseJoinToken(s string) (token, pin string, err error) {
	parts := strings.Split(strings.TrimSpace(s), ".")
	if len(parts) != 3 || parts[0] != joinPrefix || parts[1] == "" {
		return "", "", errors.New("coordlink: not a NETTRADES join token (nte1.<token>.<pin>)")
	}
	pin = "sha256:" + parts[2]
	if !pinRE.MatchString(pin) {
		return "", "", errors.New("coordlink: the join token's pin is malformed")
	}
	return parts[1], pin, nil
}

// verifyPinned returns a tls.Config.VerifyConnection function that accepts
// only a server certificate issued by the authority with the pinned key,
// for host. host is passed in rather than read from the connection state:
// for an IP address no server name is sent, the state's ServerName is
// empty, and x509 would then skip the name check.
func verifyPinned(pin, host string) func(tls.ConnectionState) error {
	want, _ := hex.DecodeString(strings.TrimPrefix(pin, "sha256:"))
	return func(cs tls.ConnectionState) error {
		if len(cs.PeerCertificates) == 0 {
			return errors.New("coordlink: the Coordinator sent no certificate")
		}
		var ca *x509.Certificate
		for _, c := range cs.PeerCertificates[1:] {
			sum := sha256.Sum256(c.RawSubjectPublicKeyInfo)
			if c.IsCA && subtle.ConstantTimeCompare(sum[:], want) == 1 {
				ca = c
				break
			}
		}
		if ca == nil {
			return errors.New("coordlink: the Coordinator's certificate does not match the pin from the join token")
		}
		roots := x509.NewCertPool()
		roots.AddCert(ca)
		_, err := cs.PeerCertificates[0].Verify(x509.VerifyOptions{
			Roots:     roots,
			DNSName:   host,
			KeyUsages: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		})
		if err != nil {
			return fmt.Errorf("coordlink: the Coordinator's certificate is not valid for %s: %w", host, err)
		}
		return nil
	}
}

// PinnedClient is an HTTPS client for the Coordinator at host (a name or
// IP address, without port) that trusts only the authority with pin.
func PinnedClient(host, pin string, timeout time.Duration) (*http.Client, error) {
	if !pinRE.MatchString(pin) {
		return nil, errors.New("coordlink: the pin must be sha256:<64 lowercase hex>")
	}
	if host == "" {
		return nil, errors.New("coordlink: no Coordinator host")
	}
	tr := &http.Transport{
		Proxy: nil, // never through a proxy from the environment
		TLSClientConfig: &tls.Config{
			// Both ends are NETTRADES code: TLS 1.3 only.
			MinVersion: tls.VersionTLS13,
			// The standard check against the system's authorities is
			// replaced, not skipped: VerifyConnection checks the chain
			// against the pinned authority and the address dialled.
			InsecureSkipVerify: true,
			VerifyConnection:   verifyPinned(pin, host),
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

// clientFor picks the client for a Coordinator address: pinned TLS for
// https (a pin is required), plain for http to this computer.
func clientFor(base, pin string, timeout time.Duration) (*http.Client, error) {
	if strings.HasPrefix(base, "https://") {
		if pin == "" {
			return nil, errors.New("coordlink: an https Coordinator needs the pin: enrol with the join token (nte1.…) the Coordinator gave")
		}
		u, err := url.Parse(base)
		if err != nil {
			return nil, err
		}
		return PinnedClient(u.Hostname(), pin, timeout)
	}
	return plainClient(timeout), nil
}

// ClientFor is the client heartbeats use for an enrolment.
func ClientFor(e Enrolment, timeout time.Duration) (*http.Client, error) {
	return clientFor(e.CoordinatorURL, e.CAPin, timeout)
}
