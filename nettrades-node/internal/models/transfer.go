// =============================================================================
// FILE: nettrades-node/internal/models/transfer.go
// PURPOSE:
//   Moves the bytes of one download into its partFile.
//
//   A model is several gigabytes and home connections break, so a lost
//   connection isn't the end: the transfer waits a little and asks for the
//   rest of the file with an HTTP range. It gives up after maxTries attempts
//   in a row that brought nothing new; what has arrived is kept, and the
//   person can continue later. A connection that is open but silent for
//   "stall" counts as lost. Only the time spent waiting for the site counts,
//   not the time the drive needs to save what has arrived.
//
//   Not tried again, because it would end the same way: an answer such as
//   404, an address that must not be reached, an untrusted certificate, a
//   file over the size limit, a full drive, a wrong checksum.
//
//   A server can answer a range request in three ways, and all three end in
//   the right file: 206 with exactly the bytes asked for continues it; 200
//   sends the whole file, so the part starts again from empty; and a 206 for
//   other bytes, or for a file of another size, is not used. In every case
//   the SHA-256 of the whole file decides.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package models

import (
	"context"
	"crypto/tls"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strconv"
	"strings"
	"time"
)

// timing holds the waits, so that tests don't need minutes.
type timing struct {
	stall     time.Duration // waiting this long for the next data: the connection is lost
	backoff   []time.Duration
	maxTries  int           // attempts in a row without new data before giving up
	maxWait   time.Duration // the longest Retry-After that is followed
	syncEvery int64         // bytes between two flushes to the disk
}

var defaultTiming = timing{
	stall: 60 * time.Second,
	backoff: []time.Duration{time.Second, 2 * time.Second, 5 * time.Second, 10 * time.Second,
		20 * time.Second, 30 * time.Second},
	maxTries:  8,
	maxWait:   2 * time.Minute,
	syncEvery: 256 << 20,
}

// finalError is an error that trying again won't change.
type finalError struct {
	err     error
	discard bool // what has arrived is of no use either
}

func (e *finalError) Error() string { return e.err.Error() }
func (e *finalError) Unwrap() error { return e.err }

func final(format string, a ...any) error   { return &finalError{err: fmt.Errorf(format, a...)} }
func discard(format string, a ...any) error { return &finalError{fmt.Errorf(format, a...), true} }

// laterError is an answer that asks us to come back after a while.
type laterError struct {
	status string
	after  time.Duration
	queued bool // the Coordinator serves many computers now: our turn comes
}

func (e *laterError) Error() string {
	if e.queued {
		return "the Coordinator says " + e.status
	}
	return "the site answered " + e.status
}

var errStalled = errors.New("nothing arrived for a while")

// fetch downloads j until the file is complete, an error is final, or ctx
// ends. When it ends early, kept says whether what has arrived stays on the
// disk for later.
func (d *Downloader) fetch(ctx context.Context, j *job) (kept bool, err error) {
	d.mu.Lock()
	req := j.req
	d.mu.Unlock()
	root, err := d.open()
	if err != nil {
		return false, err
	}
	defer root.Close() // after the file in it, which is closed below
	p, err := openPart(root, req, d.sync)
	if err != nil {
		return false, err
	}
	done := false
	defer func() {
		if !done {
			var fe *finalError
			keep := !(errors.As(err, &fe) && fe.discard) && !errors.Is(context.Cause(ctx), errRemoved)
			kept = p.leave(keep)
		}
	}()

	if p.meta.Safe > 0 {
		d.note(j, func(x *Job) { x.Phase, x.Downloaded, x.Total = PhaseChecking, p.meta.Safe, p.meta.Total })
		if err := p.rehash(ctx); err != nil {
			return false, err
		}
	}
	for tries := 0; ; {
		got, err := d.attempt(ctx, j, req, p)
		if err == nil {
			break
		}
		var fe *finalError
		if ctx.Err() != nil || errors.As(err, &fe) {
			return false, err
		}
		if got > 0 {
			tries = 0
		}
		var later *laterError
		if queued := errors.As(err, &later) && later.queued; !queued {
			tries++
		}
		if tries >= d.timing.maxTries {
			return false, fmt.Errorf("%w (tried %d times)", err, tries)
		}
		wait := d.timing.backoff[min(max(tries, 1), len(d.timing.backoff))-1]
		if later != nil && later.after > wait {
			wait = min(later.after, d.timing.maxWait)
		}
		d.note(j, func(x *Job) { x.Phase, x.Error = PhaseWaiting, err.Error() })
		select {
		case <-time.After(wait):
		case <-ctx.Done():
			return false, ctx.Err()
		}
	}
	if got := p.sum(); req.SHA256 != "" && got != req.SHA256 {
		return false, discard("sha256 mismatch: got %s want %s", got, req.SHA256)
	}
	done = true
	if err := p.finish(); err != nil {
		done = false
		return false, err
	}
	return false, nil
}

// attempt asks for the bytes that are missing and writes them. It returns
// how many arrived. A nil error means that the server sent everything.
func (d *Downloader) attempt(ctx context.Context, j *job, dr Request, p *partFile) (got int64, err error) {
	actx, cancel := context.WithCancelCause(ctx)
	defer cancel(nil)
	resp, from, err := d.ask(actx, dr, p.size)
	if from != "" {
		d.note(j, func(x *Job) { x.From = from })
	}
	if err != nil {
		var cert *tls.CertificateVerificationError
		if errors.Is(err, errForbidden) || errors.Is(err, errRedirects) || errors.Is(err, errNotHTTPS) || errors.As(err, &cert) {
			return 0, final("%w", err)
		}
		return 0, err
	}
	defer resp.Body.Close()

	total := int64(-1)
	switch resp.StatusCode {
	case http.StatusOK:
		total = resp.ContentLength
		if p.size > 0 { // the whole file from the beginning
			if err := p.restart(); err != nil {
				return 0, final("%w", err)
			}
		}
	case http.StatusPartialContent:
		from, size, ok := contentRange(resp.Header.Get("Content-Range"))
		if !ok || from != p.size || (p.meta.Total >= 0 && size >= 0 && size != p.meta.Total) {
			if err := p.restart(); err != nil {
				return 0, final("%w", err)
			}
			return 0, errors.New("the site offered another part of the file than the one asked for")
		}
		total = size
		if total < 0 && resp.ContentLength >= 0 {
			total = p.size + resp.ContentLength
		}
	case http.StatusRequestedRangeNotSatisfiable:
		// Nothing after the last byte we have: the file is complete, or it is
		// a shorter one than ours.
		if _, size, _ := contentRange(resp.Header.Get("Content-Range")); size == p.size && p.size > 0 {
			return 0, nil
		}
		if p.size == 0 {
			return 0, final("the site answered %s", resp.Status)
		}
		if err := p.restart(); err != nil {
			return 0, final("%w", err)
		}
		return 0, errors.New("the site has a shorter file than expected")
	case http.StatusRequestTimeout, http.StatusTooEarly, http.StatusTooManyRequests,
		http.StatusInternalServerError, http.StatusBadGateway, http.StatusServiceUnavailable, http.StatusGatewayTimeout:
		after := retryAfter(resp.Header.Get("Retry-After"))
		if from == FromCoordinator && resp.StatusCode == http.StatusServiceUnavailable && after > 0 {
			return 0, &laterError{"that many computers are getting models now", after, true}
		}
		return 0, &laterError{resp.Status, after, false}
	default:
		return 0, final("server answered %s", resp.Status)
	}
	if total > d.MaxBytes {
		return 0, discard("file is %d bytes, over the %d byte limit", total, d.MaxBytes)
	}
	if err := d.room(total - p.size); total >= 0 && err != nil {
		return 0, err
	}
	p.meta.Total = total
	d.note(j, func(x *Job) {
		x.Phase, x.Downloaded, x.Total, x.Error = PhaseDownloading, p.size, total, ""
	})

	stall := time.AfterFunc(d.timing.stall, func() { cancel(errStalled) })
	defer stall.Stop()
	buf := make([]byte, 1<<20)
	for {
		// The clock runs only while we wait for the site. Saving 256 MB can
		// take a slow drive longer than a minute, and the site isn't silent
		// then: we aren't listening.
		stall.Reset(d.timing.stall)
		k, rerr := resp.Body.Read(buf)
		stall.Stop()
		if k > 0 {
			if p.size+int64(k) > d.MaxBytes {
				return got, discard("download exceeded the %d byte limit", d.MaxBytes)
			}
			if werr := p.write(buf[:k]); werr != nil {
				return got, writeFailed(werr)
			}
			got += int64(k)
			d.progress(j, p.size)
			if dr.SHA256 != "" && p.size-p.saved >= d.timing.syncEvery {
				if err := p.flush(); err != nil {
					return got, writeFailed(err)
				}
			}
		}
		if errors.Is(rerr, io.EOF) {
			break
		}
		if rerr != nil {
			if errors.Is(context.Cause(actx), errStalled) {
				return got, errStalled
			}
			return got, rerr
		}
	}
	if total >= 0 && p.size != total {
		return got, fmt.Errorf("short download: got %d of %d bytes", p.size, total)
	}
	return got, nil
}

// room refuses a download that would fill the drive.
func (d *Downloader) room(need int64) error {
	free := d.Free()
	if free < 0 || need+d.Reserve <= free {
		return nil
	}
	return final("not enough space on this drive: the download needs %s more, and %s is free", gigabytes(need), gigabytes(free))
}

func gigabytes(n int64) string { return fmt.Sprintf("%.1f GB", float64(n)/(1<<30)) }

func writeFailed(err error) error {
	for _, full := range diskFull {
		if errors.Is(err, full) {
			return final("the drive is full: %w", err)
		}
	}
	return final("%w", err)
}

// contentRange reads "bytes 5-9/10" (5, 10) and "bytes */10" (-1, 10). A
// size the server doesn't know ("*") is -1.
func contentRange(h string) (from, size int64, ok bool) {
	rest, found := strings.CutPrefix(h, "bytes ")
	span, total, slash := strings.Cut(rest, "/")
	if !found || !slash {
		return -1, -1, false
	}
	size = -1
	if total != "*" {
		n, err := strconv.ParseInt(total, 10, 64)
		if err != nil || n < 0 {
			return -1, -1, false
		}
		size = n
	}
	if span == "*" {
		return -1, size, false
	}
	first, _, dash := strings.Cut(span, "-")
	n, err := strconv.ParseInt(first, 10, 64)
	if !dash || err != nil || n < 0 {
		return -1, -1, false
	}
	return n, size, true
}

// retryAfter reads the header in seconds; the date form is not used here.
func retryAfter(h string) time.Duration {
	n, err := strconv.Atoi(strings.TrimSpace(h))
	if err != nil || n < 0 || n > 86400 {
		return 0
	}
	return time.Duration(n) * time.Second
}

// note changes what the API shows for j.
func (d *Downloader) note(j *job, change func(*Job)) {
	d.mu.Lock()
	defer d.mu.Unlock()
	change(&j.Job)
}

// sample is how much had arrived at one moment.
type sample struct {
	at   time.Time
	size int64
}

const (
	speedWindow = 5 * time.Second
	sampleEvery = 250 * time.Millisecond
)

func (d *Downloader) progress(j *job, size int64) {
	d.mu.Lock()
	defer d.mu.Unlock()
	j.Downloaded = size
	now := time.Now()
	if n := len(j.samples); n > 0 && now.Sub(j.samples[n-1].at) < sampleEvery {
		return
	}
	j.samples = append(recent(j.samples, now), sample{now, size})
}

func recent(s []sample, now time.Time) []sample {
	for len(s) > 0 && now.Sub(s[0].at) > speedWindow {
		s = s[1:]
	}
	return s
}

// speed is the bytes per second over the last seconds up to now, so that it
// falls to 0 when nothing arrives any more.
func speed(s []sample, now time.Time) int64 {
	s = recent(s, now)
	if len(s) < 2 {
		return 0
	}
	took := now.Sub(s[0].at)
	if took < sampleEvery {
		return 0
	}
	return int64(float64(s[len(s)-1].size-s[0].size) / took.Seconds())
}
