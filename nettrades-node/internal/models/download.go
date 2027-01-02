// =============================================================================
// FILE: nettrades-node/internal/models/download.go
// PURPOSE:
//   Model downloads: fetch one .gguf into the models directory, in the
//   background, and let the person pause it, continue it or cancel it.
//
//     Start    begin (or continue) a download of a file
//     Pause    stop, and keep what has arrived
//     Resume   continue a paused or failed download
//     Remove   stop, and delete what has arrived
//     List     every download of this run, and the unfinished ones an
//              earlier run left behind (Recover)
//
//   An enrolled NODE asks its Coordinator first (#617, ADR-048 decision 5) and
//   gets the file from the internet only when the Coordinator doesn't have it
//   and the organisation allows the internet (source.go).
//
//   transfer.go moves the bytes (retries, continuing with an HTTP range);
//   partfile.go keeps them on disk until the file is complete.
//
//   Hardening, because the URL comes from the Launcher (and through it,
//   potentially from a catalog or a user):
//     - https only, no credentials in the URL;
//     - a SHA-256 is REQUIRED unless the caller explicitly sets
//       AllowUnverified (the Launcher only does that after the user has
//       confirmed an unverified download in the UI);
//     - the file name is validated by engine.ValidModelName, and every file
//       is reached through the models directory (os.Root), which refuses a
//       name or a link that leads out of it;
//     - the connection is refused if the host resolves to a loopback,
//       private, link-local, multicast, unspecified, CGNAT, benchmarking or
//       reserved address (no SSRF into the LAN or into the daemon itself);
//       the check runs in the dialer on the address actually dialled, so DNS
//       rebinding and redirects cannot bypass it;
//     - environment proxies are NOT used (a proxy would be dialled instead of
//       the real host and defeat the check);
//     - redirects are followed only to https and are re-checked the same way;
//     - the download goes to <name>.part and is renamed only when complete
//       and, if a SHA-256 was supplied, only when the digest of the whole
//       file matches, however many pieces it arrived in;
//     - a hard size cap, and room left free on the drive.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package models

import (
	"context"
	"crypto/rand"
	"crypto/tls"
	"encoding/hex"
	"errors"
	"fmt"
	"io/fs"
	"net"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
)

const (
	// DefaultMaxBytes is bigger than any model we expect.
	DefaultMaxBytes int64 = 512 << 30 // 512 GiB
	// DefaultReserve is the room a download leaves free on the drive: a full
	// drive makes the whole computer misbehave.
	DefaultReserve int64 = 1 << 30 // 1 GiB
)

type State string

const (
	StateRunning State = "running"
	StatePaused  State = "paused" // stopped; Resume continues where it stopped
	StateDone    State = "done"
	StateFailed  State = "failed"
)

// Phase says what a running download is doing.
type Phase string

const (
	PhaseConnecting  Phase = "connecting"
	PhaseChecking    Phase = "checking"    // reading what an earlier run fetched
	PhaseDownloading Phase = "downloading" // bytes are arriving
	PhaseWaiting     Phase = "waiting"     // the connection was lost; Error says why
)

var (
	ErrNoSuchDownload = errors.New("no such download")
	ErrNotRunning     = errors.New("this download isn't running")
	ErrRunning        = errors.New("this download is already running")
	ErrNotResumable   = errors.New("this download can't be continued; start it again")
	ErrNotPausable    = errors.New("a file without a checksum can't be paused: what has arrived could not be checked later")

	// ErrNoCoordinator: this NODE has none, or the link to it doesn't work.
	ErrNoCoordinator = errors.New("this NODE isn't connected to a Coordinator")

	errForbidden = errors.New("refusing to connect to")
	errRedirects = errors.New("too many redirects")
	errNotHTTPS  = errors.New("redirect to non-https refused")

	// Why a running download was stopped (the cause of its context).
	errPaused  = errors.New("paused")
	errRemoved = errors.New("removed")
)

// Job is the observable state of one download.
type Job struct {
	ID         string `json:"id"`
	Filename   string `json:"filename"`
	State      State  `json:"state"`
	Phase      Phase  `json:"phase,omitempty"` // only while running
	Downloaded int64  `json:"downloaded_bytes"`
	Total      int64  `json:"total_bytes"`                // -1 when the server did not say
	Speed      int64  `json:"bytes_per_second"`           // over the last seconds; 0 when nothing arrives
	Resumable  bool   `json:"resumable"`                  // Resume continues it, now or after a restart
	From       string `json:"from,omitempty"`             // the site's host name, or FromCoordinator
	Only       bool   `json:"coordinator_only,omitempty"` // no site is asked for it
	SHA256     string `json:"sha256,omitempty"`           // the pinned digest, "" for an unverified download
	Error      string `json:"error,omitempty"`
}

// job is a Job with what is needed to run it (again). Its fields are guarded
// by Downloader.mu.
type job struct {
	Job
	seq     int
	req     Request
	samples []sample // the last seconds of progress, for the speed
	// While it runs: cancel stops it with a cause, done is closed when it has
	// ended and its state is final.
	cancel context.CancelCauseFunc
	done   chan struct{}
}

type Downloader struct {
	Dir      string
	MaxBytes int64
	Reserve  int64 // bytes to leave free on the drive
	// Client is injectable for tests; production uses NewClient().
	Client *http.Client
	// FreeBytes reports the free space of the drive a directory is on. An
	// error means "not known", and the download goes ahead.
	FreeBytes func(dir string) (int64, error)
	// Coordinator is where an enrolled NODE asks first; nil on a NODE alone.
	Coordinator Coordinator
	// Internet reports whether models may come from the internet now. nil:
	// they may.
	Internet func() bool

	timing timing               // transfer.go
	sync   func(*os.File) error // puts a file on the disk; a test can make it slow

	mu   sync.Mutex
	jobs map[string]*job
	seq  int
	wg   sync.WaitGroup
}

func NewDownloader(dir string) *Downloader {
	return &Downloader{Dir: dir, MaxBytes: DefaultMaxBytes, Reserve: DefaultReserve,
		Client: NewClient(), FreeBytes: freeBytes, timing: defaultTiming, sync: (*os.File).Sync,
		jobs: map[string]*job{}}
}

// Extra blocked ranges that the net.IP predicates do not cover.
var blockedNets = func() []*net.IPNet {
	var out []*net.IPNet
	for _, c := range []string{
		"0.0.0.0/8",      // "this network"
		"100.64.0.0/10",  // CGNAT shared address space
		"192.0.0.0/24",   // IETF protocol assignments
		"198.18.0.0/15",  // benchmarking
		"240.0.0.0/4",    // reserved, incl. broadcast
		"64:ff9b:1::/48", // local-use NAT64
		"2001:db8::/32",  // documentation
	} {
		_, n, _ := net.ParseCIDR(c)
		out = append(out, n)
	}
	return out
}()

// forbiddenIP reports addresses a model download must never connect to.
// IPv4-mapped IPv6 addresses (::ffff:10.0.0.1) are checked as IPv4.
func forbiddenIP(ip net.IP) bool {
	if v4 := ip.To4(); v4 != nil {
		ip = v4
	}
	if ip.IsLoopback() || ip.IsPrivate() || ip.IsLinkLocalUnicast() ||
		ip.IsLinkLocalMulticast() || ip.IsInterfaceLocalMulticast() ||
		ip.IsUnspecified() || ip.IsMulticast() {
		return true
	}
	for _, n := range blockedNets {
		if n.Contains(ip) {
			return true
		}
	}
	return false
}

// GuardAddress is the dial-time check: address is "ip:port" as dialled.
func GuardAddress(address string) error {
	host, _, err := net.SplitHostPort(address)
	if err != nil {
		return err
	}
	if ip := net.ParseIP(host); ip == nil || forbiddenIP(ip) {
		return fmt.Errorf("%w %s", errForbidden, host)
	}
	return nil
}

// NewClient returns the production client: GuardAddress on every dial
// (initial request and every redirect), https-only redirects, no proxy.
func NewClient() *http.Client { return NewClientWithGuard(GuardAddress, nil) }

// NewClientWithGuard is NewClient with an injectable dial guard and TLS root
// pool. Tests use it to reach an httptest TLS server while still exercising
// the redirect and dial-guard paths.
func NewClientWithGuard(guard func(address string) error, tlsCfg *tls.Config) *http.Client {
	d := &net.Dialer{
		Timeout: 15 * time.Second,
		Control: func(_, address string, _ syscall.RawConn) error { return guard(address) },
	}
	return &http.Client{
		Transport: &http.Transport{
			Proxy:                 nil, // never use HTTP(S)_PROXY: see header
			DialContext:           d.DialContext,
			TLSClientConfig:       tlsCfg,
			TLSHandshakeTimeout:   15 * time.Second,
			ResponseHeaderTimeout: 60 * time.Second,
			// The file exactly as it is stored: byte positions, and so
			// continuing a download, only make sense without compression.
			DisableCompression: true,
		},
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if len(via) >= 5 {
				return errRedirects
			}
			if req.URL.Scheme != "https" {
				return errNotHTTPS
			}
			return nil
		},
	}
}

// Request is one download request (the JSON body of POST /v1/models/download).
type Request struct {
	URL             string `json:"url"`
	Filename        string `json:"filename"`
	SHA256          string `json:"sha256"`
	AllowUnverified bool   `json:"allow_unverified"`
	// Coordinator: only from the Coordinator, by its SHA-256. No URL then.
	Coordinator bool `json:"coordinator,omitempty"`
}

// check validates a request and returns it in its normal form, with the name
// of the place that it comes from.
func (r Request) check() (Request, string, error) {
	from := FromCoordinator
	if r.Coordinator {
		if r.URL != "" || r.SHA256 == "" {
			return r, "", errors.New("a model from the Coordinator is asked for by its sha256, without a url")
		}
	} else {
		u, err := url.Parse(r.URL)
		if err != nil || u.Scheme != "https" || u.Host == "" || u.User != nil {
			return r, "", errors.New("url must be an https URL without credentials")
		}
		from = u.Hostname()
	}
	if !engine.ValidModelName(r.Filename) {
		return r, "", errors.New("filename must be a plain *.gguf name (letters, digits, . _ -)")
	}
	r.SHA256 = strings.ToLower(strings.TrimSpace(r.SHA256))
	switch {
	case r.SHA256 != "":
		if b, err := hex.DecodeString(r.SHA256); err != nil || len(b) != 32 {
			return r, "", errors.New("sha256 must be 64 hex characters")
		}
	case !r.AllowUnverified:
		return r, "", errors.New("sha256 is required (set allow_unverified only after the user has accepted an unverified download)")
	}
	return r, from, nil
}

// open returns the models directory, and makes it when it isn't there yet.
// The caller closes it.
func (d *Downloader) open() (*os.Root, error) {
	if err := os.MkdirAll(d.Dir, 0o755); err != nil {
		return nil, err
	}
	return os.OpenRoot(d.Dir)
}

// exists reports whether something in the models directory has this name.
func exists(root *os.Root, name string) bool {
	_, err := root.Lstat(name)
	return err == nil
}

// Start validates the request and begins the download in the background,
// until ctx ends. When part of the same file (by its SHA-256) is already
// here, from any site, the download continues from there.
func (d *Downloader) Start(ctx context.Context, req Request) (Job, error) {
	req, from, err := req.check()
	if err != nil {
		return Job{}, err
	}
	if req.Coordinator && d.Coordinator == nil {
		return Job{}, ErrNoCoordinator
	}
	root, err := d.open()
	if err != nil {
		return Job{}, err
	}
	defer root.Close()
	if exists(root, req.Filename) {
		return Job{}, errors.New("model already exists: " + req.Filename)
	}

	d.mu.Lock()
	defer d.mu.Unlock()
	for id, j := range d.jobs {
		if !strings.EqualFold(j.Filename, req.Filename) {
			continue
		}
		if j.cancel != nil {
			return Job{}, errors.New("a download of " + req.Filename + " is already running")
		}
		delete(d.jobs, id) // an earlier attempt: this one takes its place
	}
	d.seq++
	j := &job{seq: d.seq, req: req, Job: Job{ID: newID(), Filename: req.Filename, Total: -1,
		From: from, Only: req.Coordinator, SHA256: req.SHA256}}
	if m, ok := readMeta(root, req.Filename); ok && m.SHA256 == req.SHA256 {
		j.Downloaded, j.Total = m.Safe, m.Total // shown from the first moment
	}
	d.jobs[j.ID] = j
	d.launch(ctx, j)
	return d.show(j), nil
}

// launch runs j in the background. The caller holds d.mu.
func (d *Downloader) launch(parent context.Context, j *job) {
	ctx, cancel := context.WithCancelCause(parent)
	j.cancel, j.done = cancel, make(chan struct{})
	j.State, j.Phase, j.Error, j.samples = StateRunning, PhaseConnecting, "", nil
	j.Resumable = j.req.SHA256 != ""
	d.wg.Add(1)
	go func() {
		defer d.wg.Done()
		kept, err := d.fetch(ctx, j)
		d.mu.Lock()
		defer d.mu.Unlock()
		defer close(j.done)
		stopped := ctx.Err() != nil // paused, removed, or the daemon is stopping
		cancel(nil)
		j.cancel, j.Phase, j.samples = nil, "", nil
		j.Resumable = err != nil && j.req.SHA256 != ""
		switch {
		case err == nil:
			j.State = StateDone
		case stopped && kept:
			j.State = StatePaused
		default:
			j.State, j.Error = StateFailed, err.Error()
			if !kept {
				j.Downloaded = 0
			}
		}
	}()
}

// show is what the API answers for j. The caller holds d.mu.
func (d *Downloader) show(j *job) Job {
	out := j.Job
	out.Speed = speed(j.samples, time.Now())
	return out
}

// Get returns a job by id.
func (d *Downloader) Get(id string) (Job, bool) {
	d.mu.Lock()
	defer d.mu.Unlock()
	j, ok := d.jobs[id]
	if !ok {
		return Job{}, false
	}
	return d.show(j), true
}

// List returns every download, in the order they were started.
func (d *Downloader) List() []Job {
	d.mu.Lock()
	defer d.mu.Unlock()
	js := make([]*job, 0, len(d.jobs))
	for _, j := range d.jobs {
		js = append(js, j)
	}
	sort.Slice(js, func(a, b int) bool { return js[a].seq < js[b].seq })
	out := make([]Job, 0, len(js))
	for _, j := range js {
		out = append(out, d.show(j))
	}
	return out
}

// Pause stops a running download and keeps what has arrived. It returns when
// the download has ended, or with ctx's error when that takes too long.
func (d *Downloader) Pause(ctx context.Context, id string) (Job, error) {
	d.mu.Lock()
	j, ok := d.jobs[id]
	switch {
	case !ok:
		d.mu.Unlock()
		return Job{}, ErrNoSuchDownload
	case j.cancel == nil:
		d.mu.Unlock()
		return Job{}, ErrNotRunning
	case j.req.SHA256 == "":
		d.mu.Unlock()
		return Job{}, ErrNotPausable
	}
	return d.stop(ctx, j, errPaused)
}

// stop ends j, which is running, with cause and waits for it. The caller
// holds d.mu; stop releases it.
func (d *Downloader) stop(ctx context.Context, j *job, cause error) (Job, error) {
	done := j.done
	j.cancel(cause)
	d.mu.Unlock()
	select {
	case <-done:
	case <-ctx.Done():
		return Job{}, ctx.Err()
	}
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.show(j), nil
}

// Resume continues a paused or failed download, until ctx ends.
func (d *Downloader) Resume(ctx context.Context, id string) (Job, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	j, ok := d.jobs[id]
	switch {
	case !ok:
		return Job{}, ErrNoSuchDownload
	case j.cancel != nil:
		return Job{}, ErrRunning
	case !j.Resumable:
		return Job{}, ErrNotResumable
	}
	root, err := d.open()
	if err != nil {
		return Job{}, err
	}
	defer root.Close()
	// Another file may have taken the name in the meantime.
	if exists(root, j.Filename) {
		return Job{}, errors.New("model already exists: " + j.Filename)
	}
	d.launch(ctx, j)
	return d.show(j), nil
}

// Remove forgets a download. An unfinished one is stopped first, and what
// has arrived is deleted; a finished model stays.
func (d *Downloader) Remove(ctx context.Context, id string) error {
	d.mu.Lock()
	j, ok := d.jobs[id]
	if !ok {
		d.mu.Unlock()
		return ErrNoSuchDownload
	}
	if j.cancel != nil {
		if _, err := d.stop(ctx, j, errRemoved); err != nil {
			return err
		}
	} else {
		d.mu.Unlock()
	}
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.jobs[id] != j { // removed or replaced while we waited
		return nil
	}
	if j.State != StateDone {
		root, err := d.open()
		if err != nil {
			return err
		}
		defer root.Close()
		if err := removePart(root, j.Filename); err != nil {
			return err
		}
	}
	delete(d.jobs, id)
	return nil
}

// Recover lists the unfinished downloads an earlier run left in the models
// directory: paused when they can be continued, failed when they can only be
// removed. The daemon calls it once, when it starts.
func (d *Downloader) Recover() {
	root, err := os.OpenRoot(d.Dir)
	if err != nil { // no models directory yet
		return
	}
	defer root.Close()
	ents, err := fs.ReadDir(root.FS(), ".")
	if err != nil {
		return
	}
	d.mu.Lock()
	defer d.mu.Unlock()
	for _, e := range ents {
		// A description without its file, or one that was being written.
		if name, _, isMeta := strings.Cut(e.Name(), metaSuffix); isMeta && engine.ValidModelName(name) {
			_, err := root.Lstat(name + partSuffix)
			if e.Name() != name+metaSuffix || errors.Is(err, os.ErrNotExist) {
				_ = root.Remove(e.Name())
			}
			continue
		}
		name, isPart := strings.CutSuffix(e.Name(), partSuffix)
		if !isPart || !engine.ValidModelName(name) || !e.Type().IsRegular() {
			continue
		}
		if exists(root, name) {
			// The model is complete, so the rest of an earlier attempt is of
			// no use to anyone.
			_ = removePart(root, name)
			continue
		}
		d.seq++
		j := &job{seq: d.seq, Job: Job{ID: newID(), Filename: name, Total: -1, State: StateFailed,
			Error: "an earlier download that didn't finish and can't be continued"}}
		if fi, err := e.Info(); err == nil {
			j.Downloaded = fi.Size()
		}
		if m, ok := readMeta(root, name); ok {
			if req, from, err := m.request(name).check(); err == nil && req.SHA256 != "" {
				j.req = req
				j.State, j.Error, j.Resumable = StatePaused, "", true
				j.From, j.Only, j.SHA256, j.Total = from, req.Coordinator, req.SHA256, m.Total
				j.Downloaded = min(j.Downloaded, m.Safe)
			}
		}
		d.jobs[j.ID] = j
	}
}

// FreeBytes is the space on dir's drive that this user can fill.
func FreeBytes(dir string) (int64, error) { return freeBytes(dir) }

// Free reports the space left on the models drive, -1 when it isn't known.
func (d *Downloader) Free() int64 {
	n, err := d.FreeBytes(d.Dir)
	if err != nil {
		return -1
	}
	return n
}

// Wait blocks until all running downloads end (used in tests).
func (d *Downloader) Wait() { d.wg.Wait() }

// WaitTimeout waits at most t for running downloads to end (their context
// should already be cancelled). It reports whether they all ended.
func (d *Downloader) WaitTimeout(t time.Duration) bool {
	done := make(chan struct{})
	go func() { d.wg.Wait(); close(done) }()
	select {
	case <-done:
		return true
	case <-time.After(t):
		return false
	}
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}
