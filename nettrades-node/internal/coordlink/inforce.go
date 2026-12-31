// The installation of the Coordinator that is in force (#669).
//
// A Coordinator can move to another computer, or be restored on one, and it
// takes its NODE authority with it. So two computers can prove that they are
// the organisation's Coordinator. The certificate of each carries a number that
// the authority signed (src/core/node_tls.py), and the one that took over last
// has the higher one. This NODE remembers the highest number that it has worked
// with, and refuses a lower one while it connects: it sends nothing there.
//
// A Coordinator from before there were numbers counts as 0. It is accepted until
// the NODE has seen a number.
package coordlink

import (
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"strconv"
	"strings"
	"sync"
)

const inForcePrefix = "urn:nettrades:in-force:"

// ErrReplaced: this Coordinator isn't the one in force any more.
var ErrReplaced = errors.New("this Coordinator was replaced by another installation, which this computer has worked with already. Ask your administrator for the address of the one in force")

// inForceOf is the number in a Coordinator's certificate; 0 when it has none.
func inForceOf(cert *x509.Certificate) int64 {
	for _, u := range cert.URIs {
		text, ok := strings.CutPrefix(u.String(), inForcePrefix)
		if !ok {
			continue
		}
		if n, err := strconv.ParseInt(text, 10, 64); err == nil && n > 0 {
			return n
		}
	}
	return 0
}

// RememberIn is the enrolment, with the numbers that its connections see kept in
// its file at path. They share the highest one.
func (e Enrolment) RememberIn(path string) Enrolment {
	e.seen = &inForce{highest: e.InForce, path: path, of: e.Organisation()}
	return e
}

// inForce is the highest number seen, in memory and in the enrolment's file.
type inForce struct {
	mu      sync.Mutex
	highest int64
	path    string
	of      string // Enrolment.Organisation: whose numbers these are
}

// check is a tls.Config.VerifyConnection: it runs once the certificate has been
// checked against the authority, and before anything is sent.
func (f *inForce) check(s tls.ConnectionState) error {
	if len(s.PeerCertificates) == 0 {
		return errors.New("coordlink: the Coordinator showed no certificate")
	}
	n := inForceOf(s.PeerCertificates[0])
	f.mu.Lock()
	defer f.mu.Unlock()
	if n < f.highest {
		return fmt.Errorf("%w (its number is %d; the highest here is %d)", ErrReplaced, n, f.highest)
	}
	if n > f.highest {
		f.highest = n
		f.save()
	}
	return nil
}

// fileMu: the heartbeats and the list of models each read the enrolment.
var fileMu sync.Mutex

// save writes the number into the enrolment, unless this computer has joined
// another organisation meanwhile or the file has a higher one. When it can't be written, as
// with a full disk, the number holds until the program ends, and the first
// connection after that writes it.
func (f *inForce) save() {
	fileMu.Lock()
	defer fileMu.Unlock()
	if f.path == "" {
		return
	}
	e, err := LoadEnrolment(f.path)
	if err != nil || e.Organisation() != f.of || e.InForce >= f.highest {
		return
	}
	e.InForce = f.highest
	_ = SaveEnrolment(f.path, e)
}
