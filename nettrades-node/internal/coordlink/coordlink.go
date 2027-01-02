// =============================================================================
// FILE: nettrades-node/internal/coordlink/coordlink.go
// PURPOSE:
//
//	The NODE daemon's link to its Coordinator (issue #181, using the
//	enrolment protocol of #167, src/core/node_enrolment.py):
//
//	  1. Enrol: the NODE sends a single-use enrolment token, its Ed25519
//	     public key and its hostname to POST /nodes/enrol. The Coordinator
//	     answers with the NODE's node_key ("nd-" + 16 hex characters) and
//	     the worker address it recorded for it. The private key never
//	     leaves the NODE (identity.go).
//	  2. Heartbeats: every Interval, POST /nodes/heartbeat with the GPU
//	     figures, carrying a short-lived token signed with the NODE's
//	     private key: a compact JWS, "EdDSA", with the claims iss (node_key),
//	     aud, iat, exp, jti (random, used once) and bh (base64url SHA-256 of
//	     the exact body). The Coordinator checks the signature first, then
//	     the claims, and identifies the NODE only from the verified token.
//
//	The token format is pinned by a test vector shared with the
//	Coordinator's Python tests (testdata/heartbeat_vector.json), so the two
//	sides can't drift apart.
//
//	Coordinator addresses (CheckCoordinatorURL): https, with the
//	Coordinator's NODE authority pinned from the join token (pin.go, #192),
//	or plain http only to this computer (loopback). LAN and WireGuard
//	addresses use https too. No user names or passwords, query strings or
//	fragments, and no link-local addresses (cloud metadata services).
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package coordlink

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/netip"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
)

// Audience is the aud claim the Coordinator requires.
const Audience = "nettrades-coordinator"

// MaxTokenSeconds is the longest a heartbeat token may live; the
// Coordinator refuses longer ones.
const MaxTokenSeconds = 60

// DefaultInterval is how often a heartbeat is sent; the Coordinator marks a
// NODE unhealthy after a few missed ones.
const DefaultInterval = 10 * time.Second

// ErrNotEnrolled: this NODE has no enrolment saved.
var ErrNotEnrolled = errors.New("coordlink: this NODE is not enrolled with a Coordinator")

var nodeKeyRE = regexp.MustCompile(`^nd-[0-9a-f]{16}$`)

var isWindows = runtime.GOOS == "windows"

// b64 is base64url without padding, as JWS uses it.
var b64 = base64.RawURLEncoding

// PublicKeyText is a public key as the Coordinator stores it: 32 raw bytes,
// base64url.
func PublicKeyText(pub ed25519.PublicKey) string { return b64.EncodeToString(pub) }

// signToken makes the heartbeat token for body. The JSON of the header and
// claims is compact, with the keys in the same order as the Coordinator's
// reference (node_enrolment.sign_heartbeat).
func signToken(key ed25519.PrivateKey, nodeKey, audience string, body []byte, iat, lifetime int64, jti string) string {
	sum := sha256.Sum256(body)
	header := `{"alg":"EdDSA","typ":"JWT"}`
	claims, _ := json.Marshal(struct {
		Iss string `json:"iss"`
		Aud string `json:"aud"`
		Iat int64  `json:"iat"`
		Exp int64  `json:"exp"`
		Jti string `json:"jti"`
		Bh  string `json:"bh"`
	}{nodeKey, audience, iat, iat + lifetime, jti, b64.EncodeToString(sum[:])})
	input := b64.EncodeToString([]byte(header)) + "." + b64.EncodeToString(claims)
	return input + "." + b64.EncodeToString(ed25519.Sign(key, []byte(input)))
}

// sign makes a token for one request of this NODE with this body, to be used
// now and once.
func (e Enrolment) sign(key ed25519.PrivateKey, body []byte) (string, error) {
	jti := make([]byte, 16)
	if _, err := rand.Read(jti); err != nil {
		return "", err
	}
	life := e.HeartbeatTokenSeconds
	if life <= 0 || life > MaxTokenSeconds {
		life = MaxTokenSeconds
	}
	return signToken(key, e.NodeKey, e.Audience, body, time.Now().Unix(), life, b64.EncodeToString(jti)), nil
}

// CheckCoordinatorURL checks a Coordinator address and returns it without a
// trailing slash. See the file header for the rules.
func CheckCoordinatorURL(s string) (string, error) {
	u, err := url.Parse(strings.TrimSpace(s))
	if err != nil || u.Host == "" || (u.Scheme != "https" && u.Scheme != "http") {
		return "", fmt.Errorf("coordlink: %q is not an http(s) address", s)
	}
	if u.User != nil || u.RawQuery != "" || u.Fragment != "" || u.Opaque != "" {
		return "", fmt.Errorf("coordlink: %q may not hold a user name, password, query or fragment", s)
	}
	if u.Path != "" && u.Path != "/" {
		return "", fmt.Errorf("coordlink: %q: give the Coordinator's address without a path", s)
	}
	host := u.Hostname()
	ip, ipErr := netip.ParseAddr(host)
	if ipErr == nil && (ip.IsLinkLocalUnicast() || ip.IsUnspecified() || ip.IsMulticast()) {
		return "", fmt.Errorf("coordlink: %q is not a Coordinator address", s)
	}
	if u.Scheme == "http" {
		local := host == "localhost" || (ipErr == nil && ip.IsLoopback())
		if !local {
			return "", fmt.Errorf("coordlink: %q: use https; plain http is allowed only to this computer", s)
		}
	}
	return u.Scheme + "://" + u.Host, nil
}

// Enrolment is what the NODE keeps after enrolling.
type Enrolment struct {
	CoordinatorURL        string    `json:"coordinator_url"`
	NodeKey               string    `json:"node_key"`
	Audience              string    `json:"audience"`
	HeartbeatTokenSeconds int64     `json:"heartbeat_token_seconds"`
	Endpoint              string    `json:"endpoint,omitempty"` // worker address the Coordinator recorded
	EnrolledAt            time.Time `json:"enrolled_at"`
	// CACert is the Coordinator's NODE authority (PEM), from the join
	// token. Required for https: it is the only authority every connection
	// trusts.
	CACert string `json:"ca_cert,omitempty"`
	// InForce is the highest number of an installation of the Coordinator that
	// this NODE has worked with (#669, inforce.go); 0 before the first.
	InForce int64 `json:"in_force,omitempty"`

	seen *inForce // RememberIn
}

// Authority is the Coordinator's NODE authority from the enrolment.
func (e Enrolment) Authority() (*x509.Certificate, error) {
	return authorityFromPEM(e.CACert)
}

// Organisation names whose NODE this is, the same after enrolling again and
// when the Coordinator has moved to another address: its authority tells it.
func (e Enrolment) Organisation() string {
	ca, err := e.Authority()
	if err != nil {
		return e.CoordinatorURL // only this computer itself, without TLS
	}
	sum := sha256.Sum256(ca.Raw)
	return "ca-" + hex.EncodeToString(sum[:16])
}

func (e Enrolment) check() error {
	base, err := CheckCoordinatorURL(e.CoordinatorURL)
	if err != nil {
		return err
	}
	if strings.HasPrefix(base, "https://") {
		if _, err := e.Authority(); err != nil {
			return fmt.Errorf("%w: enrol again with the join token", err)
		}
	}
	if !nodeKeyRE.MatchString(e.NodeKey) {
		return fmt.Errorf("coordlink: node_key %q has the wrong format", e.NodeKey)
	}
	if e.Audience != Audience {
		return fmt.Errorf("coordlink: unexpected audience %q", e.Audience)
	}
	if e.HeartbeatTokenSeconds < 1 || e.HeartbeatTokenSeconds > MaxTokenSeconds {
		return fmt.Errorf("coordlink: heartbeat token lifetime %d is out of range", e.HeartbeatTokenSeconds)
	}
	return nil
}

// Enrol enrols this NODE with the Coordinator at base, using a single-use
// enrolment token and, for https, the authority from the join token. The
// connection is checked against the authority before the token is sent. It
// returns the enrolment; the caller saves it.
func Enrol(ctx context.Context, base, token string, ca *x509.Certificate, hostname string, pub ed25519.PublicKey) (Enrolment, error) {
	base, err := CheckCoordinatorURL(base)
	if err != nil {
		return Enrolment{}, err
	}
	if strings.TrimSpace(token) == "" {
		return Enrolment{}, errors.New("coordlink: the enrolment token is empty")
	}
	client, err := clientFor(base, ca, 30*time.Second)
	if err != nil {
		return Enrolment{}, err
	}
	body, _ := json.Marshal(map[string]string{"token": strings.TrimSpace(token), "public_key": PublicKeyText(pub), "hostname": hostname})
	var out struct {
		NodeKey               string `json:"node_key"`
		Endpoint              string `json:"endpoint"`
		Audience              string `json:"audience"`
		HeartbeatTokenSeconds int64  `json:"heartbeat_token_seconds"`
	}
	if err := postJSON(ctx, client, base+"/nodes/enrol", body, "", &out); err != nil {
		return Enrolment{}, fmt.Errorf("coordlink: enrolment refused: %w", err)
	}
	e := Enrolment{
		CoordinatorURL: base, NodeKey: out.NodeKey, Endpoint: out.Endpoint, Audience: out.Audience,
		HeartbeatTokenSeconds: out.HeartbeatTokenSeconds, EnrolledAt: time.Now().UTC().Truncate(time.Second),
	}
	if strings.HasPrefix(base, "https://") {
		e.CACert = AuthorityPEM(ca)
	}
	if err := e.check(); err != nil {
		return Enrolment{}, fmt.Errorf("coordlink: the Coordinator's answer can't be used: %w", err)
	}
	return e, nil
}

// SaveEnrolment writes the enrolment atomically, readable only by the
// daemon's account.
func SaveEnrolment(path string, e Enrolment) error {
	if err := e.check(); err != nil {
		return err
	}
	b, _ := json.MarshalIndent(e, "", "  ")
	return writeAtomic(path, append(b, '\n'))
}

// LoadEnrolment reads the saved enrolment. ErrNotEnrolled when there is
// none; an error when it is corrupt or names an address that isn't allowed.
func LoadEnrolment(path string) (Enrolment, error) {
	b, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return Enrolment{}, ErrNotEnrolled
	}
	if err != nil {
		return Enrolment{}, err
	}
	var e Enrolment
	if err := json.Unmarshal(b, &e); err != nil {
		return Enrolment{}, fmt.Errorf("coordlink: %s is corrupt: %w", path, err)
	}
	if err := e.check(); err != nil {
		return Enrolment{}, fmt.Errorf("coordlink: %s: %w", path, err)
	}
	return e, nil
}

// Beat is the heartbeat body, in the Coordinator's _HeartbeatRequest shape
// (src/core/app.py). node_id is left out: a signed heartbeat is identified
// by its token.
type Beat struct {
	VRAMTotalMB       int64    `json:"vram_total_mb"`
	GPUCount          int      `json:"gpu_count"`
	GPUUtilization    float64  `json:"gpu_utilization"`
	MemoryUtilization float64  `json:"memory_utilization"`
	Temperature       float64  `json:"temperature"`
	ModelCached       bool     `json:"model_cached"`
	Timestamp         string   `json:"timestamp,omitempty"`
	RPCBackends       []string `json:"rpc_backends,omitempty"`
	PerGPUVRAMMB      []int64  `json:"per_gpu_vram_mb,omitempty"`
	Draining          bool     `json:"draining"`
	// Standby is how it stands with the model that this computer keeps ready
	// (internal/standby). An older Coordinator takes no notice of it.
	Standby string `json:"standby,omitempty"`
}

// BeatFromGPUs fills the GPU figures of a heartbeat: totals, the average
// utilisation and the highest temperature of the GPUs that report them.
func BeatFromGPUs(r gpu.Result) Beat {
	var b Beat
	var util float64
	var utilN int
	for _, g := range r.GPUs {
		b.GPUCount++
		b.VRAMTotalMB += g.VRAMTotalMiB
		b.PerGPUVRAMMB = append(b.PerGPUVRAMMB, g.VRAMTotalMiB)
		if g.UtilPercent >= 0 {
			util += float64(g.UtilPercent)
			utilN++
		}
		if g.TempC > b.Temperature {
			b.Temperature = g.TempC
		}
	}
	if utilN > 0 {
		b.GPUUtilization = util / float64(utilN)
	}
	return b
}

// The operational modes (ADR-045 decision 8), as the Coordinator names
// them: 100% Sovereign AI, Hybrid Mode and Cloud (internal/policy).
const (
	ModeSovereign = policy.ModeSovereign
	ModeHybrid    = policy.ModeHybrid
	ModeCloud     = policy.ModeCloud
)

// ModeLapse is how long a looser mode (Hybrid Mode or Cloud) holds without a
// fresh answer from the Coordinator, unless its policy sets another time.
// After it, the NODE follows 100% Sovereign AI until the next answer, so a
// change to a stricter mode can't be missed for long (ADR-045 decision 8).
const ModeLapse = policy.DefaultLapse

// Status is the link's state, for GET /health and the Launcher.
type Status struct {
	// Enrolled is always true here; a NODE on its own reports false from
	// the daemon. The Launcher tells the two apart by it.
	Enrolled  bool      `json:"enrolled"`
	NodeKey   string    `json:"node_key"`
	LastOK    time.Time `json:"last_ok"`
	LastError string    `json:"last_error,omitempty"`
	// OperationalMode is the mode in force on this NODE (Mode).
	OperationalMode string `json:"operational_mode"`
	// ModeFromCoordinator is the mode the Coordinator last sent, and
	// ModeReceivedAt when; both empty before its first answer.
	ModeFromCoordinator string    `json:"mode_from_coordinator,omitempty"`
	ModeReceivedAt      time.Time `json:"mode_received_at,omitempty"`
	// Answers: an administrator lets this computer answer questions of other
	// people (#611). False until the Coordinator has said so.
	Answers bool `json:"answers"`
	// KeepsModel is the SHA-256 of the model that this computer keeps ready for
	// them, "" for none (#939).
	KeepsModel string `json:"keeps_model,omitempty"`
	// lapseSeconds is the Coordinator's lapse time; 0 means ModeLapse.
	lapseSeconds int
}

// Heartbeater sends signed heartbeats until its context ends.
type Heartbeater struct {
	Enrolment Enrolment
	Key       ed25519.PrivateKey
	Client    *http.Client                  // from ClientFor(Enrolment): pinned TLS for https
	Interval  time.Duration                 // 0 means DefaultInterval
	Body      func(context.Context) Beat    // the figures for each beat
	Logf      func(format string, a ...any) // nil means silent
	// Policy, if set, receives the Coordinator's whole policy from each
	// answer (#184): the mode, the API formats and the lapse time.
	Policy *policy.Store

	mu     sync.Mutex
	status Status
}

// heartbeatAnswer is the part of the Coordinator's answer the NODE uses.
type heartbeatAnswer struct {
	Policy struct {
		OperationalMode string `json:"operational_mode"`
		// APIFormats is nil when the Coordinator doesn't send it (one from
		// before #184): the default formats apply.
		APIFormats       *policy.Formats `json:"api_formats"`
		ModeLapseSeconds int             `json:"mode_lapse_seconds"`
		// ModelSource is nil when the Coordinator doesn't send it (one from
		// before #310): its default, the catalogue, applies. A value that
		// isn't one of the three is cache only (policy.KnownSource).
		ModelSource *string `json:"model_source"`
		// Chats is nil when the Coordinator doesn't send it (one from before
		// #644): it has no rule for the chats on NODEs.
		Chats *policy.ChatRule `json:"chats"`
		// OwnModels is nil when the Coordinator doesn't send it (one from
		// before #616): it has no rule for the models people run.
		OwnModels *policy.OwnModels `json:"own_models"`
		// AgentTools and AgentChanges are false when the Coordinator doesn't
		// send them (one from before #645).
		AgentTools   bool `json:"agent_tools"`
		AgentChanges bool `json:"agent_changes"`
		// AgentServers are the programs with tools that people may add; not
		// sent is none (#646).
		AgentServers []policy.AgentServer `json:"agent_servers"`
		// Updates is nil when the Coordinator doesn't send it (one from
		// before #321): it has no rule for updates.
		Updates *policy.UpdateRule `json:"updates"`
		// Answers is false when the Coordinator doesn't send it (#611).
		Answers bool `json:"answers"`
		// KeepsModel is "" when the Coordinator doesn't send it (#939).
		KeepsModel string `json:"keeps_model"`
	} `json:"policy"`
}

// knownMode is m if it is one of the three modes, otherwise sovereign: a
// mode the NODE can't read is never looser than 100% Sovereign AI.
func knownMode(m string) string { return policy.KnownMode(m) }

// Mode is the operational mode in force at now: the Coordinator's last
// answer, or 100% Sovereign AI before its first answer and once a looser
// mode has gone ModeLapse without a fresh one.
func (h *Heartbeater) Mode(now time.Time) string {
	h.mu.Lock()
	defer h.mu.Unlock()
	return h.modeLocked(now)
}

func (h *Heartbeater) modeLocked(now time.Time) string {
	o := policy.Org{
		Mode:         h.status.ModeFromCoordinator,
		LapseSeconds: h.status.lapseSeconds,
		ReceivedAt:   h.status.ModeReceivedAt,
	}
	m, _ := o.ModeAt(now)
	return m
}

// Run sends a beat at once and then every Interval. A failure is logged when
// it starts and when it ends, not on every beat.
func (h *Heartbeater) Run(ctx context.Context) {
	every := h.Interval
	if every <= 0 {
		every = DefaultInterval
	}
	t := time.NewTicker(every)
	defer t.Stop()
	failing := false
	for {
		err := h.Beat(ctx)
		switch {
		case err != nil && !failing && ctx.Err() == nil:
			h.logf("heartbeat to the Coordinator failed: %v", err)
			failing = true
		case err == nil && failing:
			h.logf("heartbeats to the Coordinator work again")
			failing = false
		}
		select {
		case <-ctx.Done():
			return
		case <-t.C:
		}
	}
}

// Beat sends one heartbeat.
func (h *Heartbeater) Beat(parent context.Context) error { return h.send(parent, false) }

// Drain sends one heartbeat marked "draining": true, signed like every other.
// A GPU worker sends it when it is stopping: the Coordinator then marks it
// unavailable and sends it no new work (src/core/node_health.py), while
// work already on its rpc-server can finish. The figures are the same as an
// ordinary beat's, so the Coordinator keeps its record of the worker.
//
// Send it only after Run has returned, so no ordinary beat follows it and
// marks the worker available again (drain.go in the daemon does this).
func (h *Heartbeater) Drain(parent context.Context) error { return h.send(parent, true) }

// send signs and posts one heartbeat; draining sets the drain flag. A NODE that
// its person has paused sets it too, and the first beat after the pause doesn't.
func (h *Heartbeater) send(parent context.Context, draining bool) error {
	ctx, cancel := context.WithTimeout(parent, 10*time.Second)
	defer cancel()
	beat := h.Body(ctx)
	beat.Draining = draining || h.Policy != nil && h.Policy.Effective(time.Now()).PausedUntil != ""
	beat.Timestamp = time.Now().UTC().Format(time.RFC3339)
	body, _ := json.Marshal(beat)
	tok, err := h.Enrolment.sign(h.Key, body)
	if err != nil {
		return h.done(err)
	}
	var answer heartbeatAnswer
	err = postJSON(ctx, h.Client, h.Enrolment.CoordinatorURL+"/nodes/heartbeat", body, tok, &answer)
	if err != nil && parent.Err() != nil {
		// The daemon is stopping: not a Coordinator problem, so the status
		// keeps its last real result.
		return err
	}
	if err == nil {
		org := policy.Org{
			Mode:         knownMode(answer.Policy.OperationalMode),
			Formats:      policy.DefaultFormats(),
			LapseSeconds: max(answer.Policy.ModeLapseSeconds, 0),
			ReceivedAt:   time.Now().UTC(),
		}
		if answer.Policy.APIFormats != nil {
			org.Formats = *answer.Policy.APIFormats
		}
		org.ModelSource = policy.SourceCatalogue
		if answer.Policy.ModelSource != nil {
			org.ModelSource = policy.KnownSource(*answer.Policy.ModelSource)
		}
		chats := policy.FreeChats()
		if answer.Policy.Chats != nil {
			chats = policy.KnownChats(answer.Policy.Chats)
		}
		org.Chats = &chats
		own := policy.AnyModel()
		if answer.Policy.OwnModels != nil {
			own = policy.KnownOwnModels(answer.Policy.OwnModels)
		}
		org.OwnModels = &own
		org.AgentTools, org.AgentChanges = answer.Policy.AgentTools, answer.Policy.AgentChanges
		org.AgentServers = answer.Policy.AgentServers
		org.Updates = policy.KnownUpdates(answer.Policy.Updates)
		h.mu.Lock()
		h.status.ModeFromCoordinator = org.Mode
		h.status.ModeReceivedAt = org.ReceivedAt
		h.status.lapseSeconds = org.LapseSeconds
		h.status.Answers, h.status.KeepsModel = answer.Policy.Answers, answer.Policy.KeepsModel
		h.mu.Unlock()
		// Applies from the next request; a failure to save it is logged,
		// and the policy still holds in memory.
		if h.Policy != nil {
			if serr := h.Policy.SetOrg(org); serr != nil {
				h.logf("WARNING: could not save the Coordinator's policy: %v", serr)
			}
		}
	}
	return h.done(err)
}

// Status returns the link's state.
func (h *Heartbeater) Status() Status {
	h.mu.Lock()
	defer h.mu.Unlock()
	s := h.status
	s.NodeKey = h.Enrolment.NodeKey
	s.Enrolled = true
	s.OperationalMode = h.modeLocked(time.Now())
	if h.Policy != nil {
		// With the local settings applied: stricter wins (#184).
		s.OperationalMode = h.Policy.Effective(time.Now()).Mode
	}
	return s
}

func (h *Heartbeater) done(err error) error {
	h.mu.Lock()
	defer h.mu.Unlock()
	if err != nil {
		h.status.LastError = err.Error()
		return err
	}
	h.status.LastOK = time.Now().UTC()
	h.status.LastError = ""
	return nil
}

func (h *Heartbeater) logf(format string, a ...any) {
	if h.Logf != nil {
		h.Logf(format, a...)
	}
}

// answerMax is the longest answer that is read: the list of some thousand
// models.
const answerMax = 1 << 20

// postJSON posts body and decodes a 2xx answer into out (when not nil). A
// non-2xx answer becomes an error with the Coordinator's "detail".
func postJSON(ctx context.Context, client *http.Client, u string, body []byte, bearer string, out any) error {
	if client == nil {
		client = http.DefaultClient
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, u, bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	if bearer != "" {
		req.Header.Set("Authorization", "Bearer "+bearer)
	}
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(resp.Body, answerMax))
	if resp.StatusCode < 200 || resp.StatusCode > 299 {
		var e struct {
			Detail any `json:"detail"`
		}
		if json.Unmarshal(raw, &e) == nil && e.Detail != nil {
			return fmt.Errorf("HTTP %d: %v", resp.StatusCode, e.Detail)
		}
		return fmt.Errorf("HTTP %d", resp.StatusCode)
	}
	if out != nil {
		if err := json.Unmarshal(raw, out); err != nil {
			return fmt.Errorf("unreadable answer: %w", err)
		}
	}
	return nil
}

// writeAtomic writes a file readable only by this account: a temporary
// file in the same folder, synced, then renamed over the old one.
func writeAtomic(path string, b []byte) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, ".coordlink-*.tmp")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name()) // no-op after a successful rename
	if err := tmp.Chmod(0o600); err != nil && !isWindows {
		tmp.Close()
		return err
	}
	if _, err := tmp.Write(b); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}
