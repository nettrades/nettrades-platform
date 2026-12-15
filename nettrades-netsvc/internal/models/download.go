// =============================================================================
// FILE: nettrades-netsvc/internal/models/download.go
// PURPOSE:
//   POST /v1/models/download backend: fetch one .gguf into the models
//   directory. Hardening, because the URL comes from the Launcher (and
//   through it, potentially from a catalog or a user):
//     - https only;
//     - the file name is validated against engine.ModelNameRE and joined to
//       the models directory, so it cannot escape it;
//     - the connection is refused if the host resolves to a loopback,
//       private, link-local or unspecified address (no SSRF into the LAN or
//       into the daemon itself); the check runs on the address actually
//       dialled, so DNS rebinding does not bypass it;
//     - redirects are followed only to https and are re-checked the same way;
//     - the download goes to <name>.part and is renamed only when complete
//       and, if a SHA-256 was supplied, only when the digest matches;
//     - a hard size cap.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package models

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/engine"
)

const DefaultMaxBytes int64 = 512 << 30 // 512 GiB: bigger than any model we expect

type State string

const (
	StateRunning State = "running"
	StateDone    State = "done"
	StateFailed  State = "failed"
)

// Job is the observable state of one download.
type Job struct {
	ID         string `json:"id"`
	Filename   string `json:"filename"`
	State      State  `json:"state"`
	Downloaded int64  `json:"downloaded_bytes"`
	Total      int64  `json:"total_bytes"` // -1 when the server did not say
	Error      string `json:"error,omitempty"`
}

type Downloader struct {
	Dir      string
	MaxBytes int64
	// Client is injectable for tests; production uses NewClient().
	Client *http.Client

	mu   sync.Mutex
	jobs map[string]*Job
	wg   sync.WaitGroup
}

func NewDownloader(dir string) *Downloader {
	return &Downloader{Dir: dir, MaxBytes: DefaultMaxBytes, Client: NewClient(), jobs: map[string]*Job{}}
}

// forbiddenIP reports addresses a model download must never connect to.
func forbiddenIP(ip net.IP) bool {
	return ip.IsLoopback() || ip.IsPrivate() || ip.IsLinkLocalUnicast() ||
		ip.IsLinkLocalMulticast() || ip.IsUnspecified() || ip.IsMulticast()
}

// NewClient returns an http.Client whose dialer refuses forbidden addresses
// and which only follows https redirects.
func NewClient() *http.Client {
	d := &net.Dialer{
		Timeout: 15 * time.Second,
		Control: func(_, address string, _ syscall.RawConn) error {
			host, _, err := net.SplitHostPort(address)
			if err != nil {
				return err
			}
			if ip := net.ParseIP(host); ip == nil || forbiddenIP(ip) {
				return fmt.Errorf("refusing to connect to %s", host)
			}
			return nil
		},
	}
	return &http.Client{
		Transport: &http.Transport{DialContext: d.DialContext, TLSHandshakeTimeout: 15 * time.Second},
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if len(via) >= 5 {
				return errors.New("too many redirects")
			}
			if req.URL.Scheme != "https" {
				return errors.New("redirect to non-https refused")
			}
			return nil
		},
	}
}

// Start validates the request and begins the download in the background.
func (d *Downloader) Start(ctx context.Context, rawURL, filename, sha256hex string) (Job, error) {
	u, err := url.Parse(rawURL)
	if err != nil || u.Scheme != "https" || u.Host == "" || u.User != nil {
		return Job{}, errors.New("url must be an https URL without credentials")
	}
	if !engine.ModelNameRE.MatchString(filename) {
		return Job{}, errors.New("filename must match " + engine.ModelNameRE.String())
	}
	sha256hex = strings.ToLower(strings.TrimSpace(sha256hex))
	if sha256hex != "" {
		if b, err := hex.DecodeString(sha256hex); err != nil || len(b) != 32 {
			return Job{}, errors.New("sha256 must be 64 hex characters")
		}
	}
	if err := os.MkdirAll(d.Dir, 0o755); err != nil {
		return Job{}, err
	}
	final := filepath.Join(d.Dir, filename)
	if _, err := os.Stat(final); err == nil {
		return Job{}, errors.New("model already exists: " + filename)
	}

	id := newID()
	job := &Job{ID: id, Filename: filename, State: StateRunning, Total: -1}
	d.mu.Lock()
	for _, j := range d.jobs {
		if j.Filename == filename && j.State == StateRunning {
			d.mu.Unlock()
			return Job{}, errors.New("a download of " + filename + " is already running")
		}
	}
	d.jobs[id] = job
	d.mu.Unlock()

	d.wg.Add(1)
	go func() {
		defer d.wg.Done()
		err := d.fetch(ctx, u.String(), final, sha256hex, job)
		d.mu.Lock()
		defer d.mu.Unlock()
		if err != nil {
			job.State, job.Error = StateFailed, err.Error()
		} else {
			job.State = StateDone
		}
	}()
	return d.snapshot(job), nil
}

func (d *Downloader) snapshot(j *Job) Job {
	d.mu.Lock()
	defer d.mu.Unlock()
	return *j
}

// Get returns a job by id.
func (d *Downloader) Get(id string) (Job, bool) {
	d.mu.Lock()
	defer d.mu.Unlock()
	j, ok := d.jobs[id]
	if !ok {
		return Job{}, false
	}
	return *j, true
}

// Wait blocks until all running downloads end (used at shutdown and in tests).
func (d *Downloader) Wait() { d.wg.Wait() }

func (d *Downloader) fetch(ctx context.Context, rawURL, final, wantSHA string, job *Job) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, rawURL, nil)
	if err != nil {
		return err
	}
	resp, err := d.Client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("server answered %s", resp.Status)
	}
	if resp.ContentLength > d.MaxBytes {
		return fmt.Errorf("file is %d bytes, over the %d byte limit", resp.ContentLength, d.MaxBytes)
	}
	d.mu.Lock()
	job.Total = resp.ContentLength
	d.mu.Unlock()

	part := final + ".part"
	f, err := os.OpenFile(part, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
	if err != nil {
		return err
	}
	ok := false
	defer func() {
		f.Close()
		if !ok {
			os.Remove(part)
		}
	}()

	h := sha256.New()
	body := io.LimitReader(resp.Body, d.MaxBytes+1)
	buf := make([]byte, 1<<20)
	var n int64
	for {
		k, rerr := body.Read(buf)
		if k > 0 {
			if _, werr := f.Write(buf[:k]); werr != nil {
				return werr
			}
			h.Write(buf[:k])
			n += int64(k)
			d.mu.Lock()
			job.Downloaded = n
			d.mu.Unlock()
			if n > d.MaxBytes {
				return fmt.Errorf("download exceeded the %d byte limit", d.MaxBytes)
			}
		}
		if rerr == io.EOF {
			break
		}
		if rerr != nil {
			return rerr
		}
	}
	if resp.ContentLength >= 0 && n != resp.ContentLength {
		return fmt.Errorf("short download: got %d of %d bytes", n, resp.ContentLength)
	}
	if got := hex.EncodeToString(h.Sum(nil)); wantSHA != "" && got != wantSHA {
		return fmt.Errorf("sha256 mismatch: got %s want %s", got, wantSHA)
	}
	if err := f.Close(); err != nil {
		return err
	}
	if err := os.Rename(part, final); err != nil {
		return err
	}
	ok = true
	return nil
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}
