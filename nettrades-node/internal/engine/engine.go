// =============================================================================
// FILE: nettrades-node/internal/engine/engine.go
// PURPOSE:
//   Owns the llama-server process: which model is loaded, on which loopback
//   port, and whether it is healthy. Everything process-related is delegated
//   to internal/supervisor; this package decides the argument list.
//   llama-server always binds 127.0.0.1; only the daemon's own API
//   is reachable by the Launcher.
//   The model is chosen per request (the OpenAI "model" field) from the local
//   models directory. The daemon never substitutes a different model: an
//   unknown or missing model is an error (STRATEGIC-ROADMAP invariant).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package engine

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/fileuse"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gguf"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/supervisor"
)

// modelNameRE is the only shape of model file name the daemon will touch. It
// has no path separators, so a name can never escape the models directory.
// The extension is matched case-insensitively so "Model.GGUF" is listed and
// usable on every OS (on case-insensitive filesystems the same file could
// otherwise be visible under one spelling and refused under another).
var modelNameRE = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.(?i:gguf)$`)

// windowsReserved are device names Windows treats specially even with an
// extension ("NUL.gguf" is the null device). Refused on every OS so a model
// directory is portable.
var windowsReserved = map[string]bool{"CON": true, "PRN": true, "AUX": true, "NUL": true,
	"COM1": true, "COM2": true, "COM3": true, "COM4": true, "COM5": true, "COM6": true, "COM7": true, "COM8": true, "COM9": true,
	"LPT1": true, "LPT2": true, "LPT3": true, "LPT4": true, "LPT5": true, "LPT6": true, "LPT7": true, "LPT8": true, "LPT9": true}

// ValidModelName reports whether name is an acceptable model file name.
func ValidModelName(name string) bool {
	if !modelNameRE.MatchString(name) {
		return false
	}
	base := strings.ToUpper(strings.SplitN(name, ".", 2)[0])
	return !windowsReserved[base]
}

// partPrefix begins the name of a model's part for pictures (#933): a second
// file, the "projector", which turns a picture into what the model reads. Their
// makers call it mmproj-….gguf. It lies beside its model under that model's name,
// so which one it belongs to is never a guess.
const partPrefix = "mmproj-"

// PicturePart is the name of the file with which model can look at pictures.
func PicturePart(model string) string { return partPrefix + model }

// isPart: the file belongs to a model and is none itself.
func isPart(name string) bool {
	return len(name) >= len(partPrefix) && strings.EqualFold(name[:len(partPrefix)], partPrefix)
}

// PicturePartOf is the part of the model at path and its size, or "" when the
// model has none.
func PicturePartOf(path string) (part string, size int64) {
	part = filepath.Join(filepath.Dir(path), PicturePart(filepath.Base(path)))
	fi, err := os.Lstat(part)
	if err != nil || !fi.Mode().IsRegular() || fi.Size() == 0 {
		return "", 0
	}
	return part, fi.Size()
}

var (
	ErrBadModelName = errors.New("engine: invalid model name")
	ErrNoSuchModel  = errors.New("engine: model not found")
	// ErrNotAllowed means the organisation's rule doesn't allow the model
	// (#616).
	ErrNotAllowed = errors.New("engine: this model isn't allowed here")
	// ErrModelInUse means another program has the file open (Windows).
	ErrModelInUse = errors.New("engine: the model file is in use by another program")
	ErrClosed     = errors.New("engine: shutting down")
	// ErrTaken is returned by EnsureInstead when another model runs.
	ErrTaken = errors.New("engine: another model is loaded")
	// ErrEngineUnusable means llama-server cannot run on this machine at
	// all (missing shared library, too-old C library, wrong architecture).
	ErrEngineUnusable = errors.New("engine: llama-server cannot run on this machine")
)

// Check is the result of the startup preflight (llama-server --version).
type Check struct {
	Done    bool   `json:"done"`
	OK      bool   `json:"ok"`
	Version string `json:"version,omitempty"`
	Error   string `json:"error,omitempty"`
}

type Model struct {
	Name string `json:"name"`
	Size int64  `json:"size_bytes"`
	// From the file's GGUF metadata (#184); zero/false when it can't be
	// read. Vision: its part for pictures is here too (PicturePart).
	ContextLength uint64 `json:"context_length,omitempty"`
	ToolCalls     bool   `json:"tool_calling"`
	Vision        bool   `json:"vision"`
	// Thinking is what the model does when a request doesn't say (gguf.Info).
	Thinking string `json:"thinking,omitempty"`
}

// metaKey identifies one version of a model file, so its metadata is read
// once and read again when the file is replaced.
type metaKey struct {
	name  string
	size  int64
	mtime int64
}

type Config struct {
	ServerBin   string   // path to llama-server
	ModelsDir   string   // directory of .gguf files
	ExtraArgs   []string // e.g. -ngl 99, --ctx-size; appended after ours
	ReadyWithin time.Duration
	// RunDir holds per-run private files (the llama-server API key). The
	// daemon sets it to <data dir>/run, which inherits the data directory's
	// protection (0700 / the locked service ACL on Windows). Empty: the OS
	// temp directory (tests).
	RunDir string
	Logf   func(string, ...any)
	Super  supervisor.Config // template: timeouts
	// Admit is the memory check (#102, internal/admission), asked before
	// llama-server is started or swapped to another model: path is the
	// model to load, releasing the model it replaces ("" when none is
	// running, so its memory isn't counted as freed). An error refuses the
	// load: nothing starts, and a running model keeps running. nil: no
	// check (tests).
	Admit func(ctx context.Context, path, releasing string) error
	// Allowed is asked for every request, also when the model is running
	// already: an error (ErrNotAllowed) refuses it (#616). nil: every model
	// is allowed.
	Allowed func(ctx context.Context, path string) error
	// Chosen gives the arguments for what the person chose for this model
	// (#296, internal/modelset). They come after ExtraArgs, and the last one
	// counts in llama-server. It is asked for every request: a model that
	// runs with others is started again first. nil: nothing is chosen.
	Chosen func(ctx context.Context, model string) ([]string, error)
}

// Manager locking:
//   - opMu serialises Ensure (one load/swap at a time);
//   - mu guards the fields below and is only ever held briefly, so Status()
//     and Current() (used by /health) never wait for a model load;
//   - Close() does NOT take opMu first: it marks the manager closed, cancels
//     closeCtx (which aborts any waitReady in progress) and stops
//     llama-server immediately, then waits for an in-flight Ensure to unwind.
type Manager struct {
	cfg  Config
	opMu sync.Mutex

	mu     sync.Mutex
	sup    *supervisor.Supervisor
	cur    string
	url    string
	chosen []string // what Config.Chosen gave when cur was started
	closed bool

	closeCtx context.Context
	closeFn  context.CancelFunc
	tail     *tailBuffer

	check Check // guarded by mu

	// GGUF metadata per model file version (#184), for Models.
	metaMu sync.Mutex
	meta   map[metaKey]gguf.Info

	// llama-server API key: random per daemon run, handed to llama-server in
	// a 0600 file inside a private 0700 directory (never on its command line,
	// where `ps` would show it). Without it any local process could use the
	// engine's loopback port directly and bypass the daemon's token.
	upstreamKey string
	keyDir      string
}

func New(cfg Config) *Manager {
	if cfg.ReadyWithin == 0 {
		cfg.ReadyWithin = 120 * time.Second
	}
	if cfg.Logf == nil {
		cfg.Logf = func(string, ...any) {}
	}
	ctx, cancel := context.WithCancel(context.Background())
	return &Manager{cfg: cfg, closeCtx: ctx, closeFn: cancel, tail: newTailBuffer(40)}
}

// UpstreamKey is the bearer token the API proxy must send to llama-server.
func (m *Manager) UpstreamKey() string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.upstreamKey
}

// keyFile creates (once) the private key file and returns its path.
func (m *Manager) keyFile() (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.keyDir != "" {
		return filepath.Join(m.keyDir, "api-key"), nil
	}
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	if m.cfg.RunDir != "" {
		if err := os.MkdirAll(m.cfg.RunDir, 0o700); err != nil {
			return "", err
		}
	}
	dir, err := os.MkdirTemp(m.cfg.RunDir, "engine-") // 0700
	if err != nil {
		return "", err
	}
	key := hex.EncodeToString(b)
	p := filepath.Join(dir, "api-key")
	if err := os.WriteFile(p, []byte(key+"\n"), 0o600); err != nil {
		os.RemoveAll(dir)
		return "", err
	}
	m.keyDir, m.upstreamKey = dir, key
	return p, nil
}

// Preflight runs `llama-server --version` once and records whether the
// engine can start on this machine at all. Without it, a missing library or
// a C library that is too old (for example an Ubuntu 24.04 build on a Jetson
// running Ubuntu 22.04) only shows up as a crash loop on the first chat.
func (m *Manager) Preflight(ctx context.Context) Check {
	ctx, cancel := context.WithTimeout(ctx, 60*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, m.cfg.ServerBin, "--version")
	cmd.Dir = filepath.Dir(m.cfg.ServerBin)
	if m.cfg.Super.Env != nil {
		cmd.Env = m.cfg.Super.Env
	}
	out, err := cmd.CombinedOutput()
	c := Check{Done: true, OK: err == nil}
	text := strings.TrimSpace(string(out))
	if err == nil {
		for _, l := range strings.Split(text, "\n") {
			if strings.HasPrefix(l, "version:") {
				c.Version = strings.TrimSpace(strings.TrimPrefix(l, "version:"))
			}
		}
	} else {
		c.Error = explainEngineFailure(m.cfg.ServerBin, text, err)
		m.cfg.Logf("engine preflight FAILED: %s", c.Error)
	}
	m.mu.Lock()
	m.check = c
	m.mu.Unlock()
	return c
}

// Cards are the graphics cards that the engine can use, by the names that it
// gives them (llama-server --list-devices). It is asked as it is started for a
// model, with the same rights, so what hides a card from a model hides it here.
func (m *Manager) Cards(ctx context.Context) ([]string, error) {
	ctx, cancel := context.WithTimeout(ctx, 60*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, m.cfg.ServerBin, "--list-devices")
	cmd.Dir = filepath.Dir(m.cfg.ServerBin)
	if m.cfg.Super.Env != nil {
		cmd.Env = m.cfg.Super.Env
	}
	if m.cfg.Super.Prepare != nil {
		m.cfg.Super.Prepare(cmd)
	}
	out, err := cmd.CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("the engine doesn't say which graphics cards it can use: %w", err)
	}
	return cardsIn(string(out))
}

// A line of the list: "  Vulkan0: NVIDIA GeForce RTX 5070 Ti (16303 MiB, 15000 MiB free)".
var cardRE = regexp.MustCompile(`^\s+[A-Za-z]+\d+: (.+?) \(\d+ MiB, \d+ MiB free\)\s*$`)

func cardsIn(said string) ([]string, error) {
	_, list, ok := strings.Cut(said, "Available devices:")
	if !ok {
		return nil, errors.New("the engine doesn't say which graphics cards it can use")
	}
	cards := []string{}
	for l := range strings.Lines(list) {
		if m := cardRE.FindStringSubmatch(strings.TrimRight(l, "\r\n")); m != nil {
			cards = append(cards, m[1])
		}
	}
	return cards, nil
}

// Check returns the preflight result (Done=false until Preflight has run).
func (m *Manager) Check() Check {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.check
}

// explainEngineFailure turns a loader error into one actionable sentence.
func explainEngineFailure(bin, out string, err error) string {
	var detail string
	for _, l := range strings.Split(out, "\n") {
		if strings.Contains(l, "not found") || strings.Contains(l, "cannot open shared object") ||
			strings.Contains(l, "error while loading") || strings.Contains(l, "Exec format error") {
			detail = strings.TrimSpace(l)
			break
		}
	}
	if detail == "" {
		detail = strings.TrimSpace(lastLine(out))
	}
	if detail == "" {
		detail = err.Error()
	}
	hint := ""
	var ec interface{ ExitCode() int }
	if errors.As(err, &ec) && uint32(ec.ExitCode()) == statusDLLNotFound {
		// Windows starts the process, finds a DLL missing and exits with
		// STATUS_DLL_NOT_FOUND without printing anything.
		return fmt.Sprintf("%s does not start: a required DLL is missing (STATUS_DLL_NOT_FOUND). "+
			"The Node bundle must include the Microsoft Visual C++ runtime (msvcp140.dll, vcruntime140.dll, "+
			"vcruntime140_1.dll); reinstall the NETTRADES Launcher or install the Visual C++ Redistributable.", filepath.Base(bin))
	}
	switch {
	case strings.Contains(detail, "GLIBC_") || strings.Contains(detail, "GLIBCXX_") || strings.Contains(detail, "CXXABI_"):
		need := "a newer C/C++ runtime"
		if m := glibcRE.FindStringSubmatch(detail); m != nil {
			need = "glibc " + m[1]
		}
		hint = " The bundled inference engine needs " + need + ", which this operating system does not have" +
			" (Ubuntu 22.04 has glibc 2.35, Ubuntu 24.04 has 2.39). Update the operating system, or report this so a compatible engine build can be shipped."
	case strings.Contains(detail, ".so"):
		hint = " A system library the inference engine needs is missing; install it with the package manager."
	}
	if len(detail) > 400 {
		detail = detail[:400] + "..."
	}
	return fmt.Sprintf("%s does not start: %s.%s", filepath.Base(bin), detail, hint)
}

// statusDLLNotFound is the Windows NTSTATUS 0xC0000135.
const statusDLLNotFound = 0xC0000135

var glibcRE = regexp.MustCompile(`GLIBC_([0-9]+\.[0-9]+)`)

func lastLine(s string) string {
	ls := strings.Split(strings.TrimSpace(s), "\n")
	return ls[len(ls)-1]
}

// ReadyWithin is how long a chat request may wait for a model to load. The
// Launcher's chat timeout must be larger (see node-daemon.js).
func (m *Manager) ReadyWithin() time.Duration { return m.cfg.ReadyWithin }

// ModelPath validates name and returns its absolute path inside ModelsDir.
func (m *Manager) ModelPath(name string) (string, error) {
	if !ValidModelName(name) {
		return "", ErrBadModelName
	}
	if isPart(name) {
		return "", ErrNoSuchModel
	}
	p := filepath.Join(m.cfg.ModelsDir, name)
	fi, err := os.Lstat(p)
	if err != nil || !fi.Mode().IsRegular() {
		return "", ErrNoSuchModel
	}
	return p, nil
}

// Models lists the model files in ModelsDir, sorted by name. Symlinks, partial
// downloads (*.part) and parts for pictures are not listed.
func (m *Manager) Models() ([]Model, error) {
	ents, err := os.ReadDir(m.cfg.ModelsDir)
	if os.IsNotExist(err) {
		return []Model{}, nil
	}
	if err != nil {
		return nil, err
	}
	out := []Model{}
	for _, e := range ents {
		if e.IsDir() || !ValidModelName(e.Name()) || isPart(e.Name()) {
			continue
		}
		fi, err := e.Info()
		if err != nil || !fi.Mode().IsRegular() {
			continue
		}
		md := Model{Name: e.Name(), Size: fi.Size()}
		info := m.metadata(metaKey{e.Name(), fi.Size(), fi.ModTime().UnixNano()})
		md.ContextLength, md.ToolCalls, md.Thinking = info.ContextLength, info.ToolCalls, info.Thinking
		_, part := PicturePartOf(filepath.Join(m.cfg.ModelsDir, e.Name()))
		md.Vision = part > 0
		out = append(out, md)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// maxThinking is how many tokens a model may think before it has to answer.
// Without a limit a model that thinks in circles never answers, and keeps
// the graphics card busy. A request can choose another limit
// (reasoning_budget_tokens), and so can --llama-args.
const maxThinking = 4096

// thinkingArgs lets a model think as its maker chose, and never without end.
// A request can still switch thinking on or off (enable_thinking).
func (m *Manager) thinkingArgs(path string) []string {
	args := []string{
		"--reasoning-budget", strconv.Itoa(maxThinking),
		"--reasoning-budget-message", " I have thought about this long enough, so I answer now.",
	}
	if fi, err := os.Stat(path); err == nil &&
		m.metadata(metaKey{filepath.Base(path), fi.Size(), fi.ModTime().UnixNano()}).Thinking == "off" {
		args = append(args, "--reasoning", "off")
	}
	return args
}

// metadata returns a model's GGUF metadata, read once per version of the
// file. A file that can't be read gives empty metadata (and is read again
// next time, in case it was still being written).
func (m *Manager) metadata(k metaKey) gguf.Info {
	m.metaMu.Lock()
	if info, ok := m.meta[k]; ok {
		m.metaMu.Unlock()
		return info
	}
	m.metaMu.Unlock()
	info, err := gguf.ReadFile(filepath.Join(m.cfg.ModelsDir, k.name))
	if err != nil {
		return gguf.Info{}
	}
	m.metaMu.Lock()
	defer m.metaMu.Unlock()
	if m.meta == nil {
		m.meta = map[metaKey]gguf.Info{}
	}
	// Forget older versions of the same file.
	for old := range m.meta {
		if old.name == k.name {
			delete(m.meta, old)
		}
	}
	m.meta[k] = info
	return info
}

// Current is the loaded model name ("" when none).
func (m *Manager) Current() string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.cur
}

func (m *Manager) Status() supervisor.Status {
	m.mu.Lock()
	sup := m.sup
	m.mu.Unlock()
	if sup == nil {
		return supervisor.Status{State: supervisor.StateStopped}
	}
	return sup.Status()
}

// Ensure makes sure `model` is loaded and ready and returns llama-server's
// base URL. Calls are serialised: a second request for another model waits
// for the swap rather than racing it. A swap ends any stream still being
// served by the previous model (one model per Node at a time), so the API lets
// a request for another model wait first (internal/turns).
func (m *Manager) Ensure(ctx context.Context, model string) (string, error) {
	return m.ensure(ctx, model, nil)
}

// EnsureInstead is Ensure for a model that nobody has asked for now: it doesn't
// take the place of another one, unless that is instead.
func (m *Manager) EnsureInstead(ctx context.Context, model, instead string) (string, error) {
	return m.ensure(ctx, model, func(runs string) bool { return runs == model || runs == instead })
}

// ensure is Ensure; mayReplace, if set, is asked about the model that runs.
func (m *Manager) ensure(ctx context.Context, model string, mayReplace func(string) bool) (string, error) {
	path, err := m.ModelPath(model)
	if err != nil {
		return "", err
	}
	if c := m.Check(); c.Done && !c.OK {
		return "", fmt.Errorf("%w: %s", ErrEngineUnusable, c.Error)
	}
	m.opMu.Lock()
	defer m.opMu.Unlock()
	if m.cfg.Allowed != nil {
		if err := m.cfg.Allowed(ctx, path); err != nil {
			return "", err
		}
	}
	var chosen []string
	if m.cfg.Chosen != nil {
		if chosen, err = m.cfg.Chosen(ctx, model); err != nil {
			return "", err
		}
	}
	// With these it is another start: a part that comes later is used from the
	// next request on.
	if part, _ := PicturePartOf(path); part != "" {
		chosen = append(slices.Clone(chosen), "--mmproj", part)
	}

	// Abort the wait if either the request or the manager goes away.
	wctx, cancel := context.WithCancel(ctx)
	defer cancel()
	stop := context.AfterFunc(m.closeCtx, cancel)
	defer stop()

	m.mu.Lock()
	if m.closed {
		m.mu.Unlock()
		return "", ErrClosed
	}
	sup, cur, url, with := m.sup, m.cur, m.url, m.chosen
	m.mu.Unlock()

	running := sup != nil && cur != "" && sup.Status().State == supervisor.StateRunning
	if running && mayReplace != nil && !mayReplace(cur) {
		return "", ErrTaken
	}
	if running && cur == model && slices.Equal(with, chosen) {
		if err := waitReady(wctx, url, m.cfg.ReadyWithin, sup); err == nil {
			return url, nil
		}
	}
	if m.cfg.Admit != nil {
		releasing := ""
		if running && (cur != model || !slices.Equal(with, chosen)) {
			if p, err := m.ModelPath(cur); err == nil {
				releasing = p
			}
		}
		if err := m.cfg.Admit(ctx, path, releasing); err != nil {
			return "", err
		}
	}
	port, err := freePort()
	if err != nil {
		return "", err
	}
	keyPath, err := m.keyFile()
	if err != nil {
		return "", fmt.Errorf("engine API key: %w", err)
	}
	args := append([]string{
		"--model", path,
		"--host", "127.0.0.1",
		"--port", strconv.Itoa(port),
		"--alias", model,
		"--api-key-file", keyPath,
		// The daemon is the only client; llama.cpp's built-in web chat would
		// otherwise be served on the engine port.
		"--no-ui",
	}, m.thinkingArgs(path)...)
	args = append(args, m.cfg.ExtraArgs...)
	args = append(args, chosen...)

	if sup == nil {
		sc := m.cfg.Super
		sc.Path, sc.Args, sc.Logf = m.cfg.ServerBin, args, m.cfg.Logf
		// llama.cpp loads its backend plugins (libggml-*.so/.dll) from its
		// executable directory AND the current directory. Pin the current
		// directory to the bundle so a library dropped in whatever directory
		// the daemon was started from is never loaded into the engine.
		sc.Dir = filepath.Dir(m.cfg.ServerBin)
		sc.Stdout, sc.Stderr = m.tail, m.tail
		sc.OnExit = m.onExit
		sup = supervisor.New(sc)
		// The supervisor outlives this request: its context is Background,
		// and Close() (daemon shutdown) is what stops it.
		if err := sup.Start(context.Background()); err != nil {
			return "", err
		}
	} else if err := sup.Swap(context.Background(), args); err != nil {
		m.mu.Lock()
		m.cur, m.url = "", ""
		m.mu.Unlock()
		return "", err
	}
	newURL := "http://127.0.0.1:" + strconv.Itoa(port)
	m.mu.Lock()
	m.sup, m.cur, m.url, m.chosen = sup, model, newURL, chosen
	closed := m.closed
	m.mu.Unlock()
	if closed { // Close() ran while we were starting: do not leave a child behind
		_ = sup.Stop(context.Background())
		return "", ErrClosed
	}
	if err := waitReady(wctx, newURL, m.cfg.ReadyWithin, sup); err != nil {
		if m.closeCtx.Err() != nil {
			return "", ErrClosed
		}
		return "", fmt.Errorf("llama-server did not become ready for %s: %w", model, err)
	}
	return newURL, nil
}

// Unload stops the loaded model's llama-server and frees its memory
// (Launcher retest A4: there was no way to stop a model). The daemon keeps
// running; the next chat loads a model again. It is serialised with Ensure,
// so it waits for a load in progress instead of racing it, and like a swap it
// ends any answer still being streamed. It returns the name of the model
// that was unloaded, "" when none was loaded.
func (m *Manager) Unload(ctx context.Context) (string, error) {
	m.opMu.Lock()
	defer m.opMu.Unlock()
	return m.unload(ctx)
}

// Try asks the loaded model for one word. An error is that it doesn't answer.
func (m *Manager) Try(ctx context.Context) error {
	m.mu.Lock()
	base, model := m.url, m.cur
	m.mu.Unlock()
	if model == "" {
		return nil
	}
	body, _ := json.Marshal(map[string]any{"model": model, "max_tokens": 1, "messages": []map[string]string{{"role": "user", "content": "Hi"}}})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, strings.TrimSuffix(base, "/")+"/v1/chat/completions", bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	if k := m.UpstreamKey(); k != "" {
		req.Header.Set("Authorization", "Bearer "+k)
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if _, err := io.Copy(io.Discard, io.LimitReader(res.Body, 1<<20)); err != nil {
		return err
	}
	if res.StatusCode != http.StatusOK {
		return fmt.Errorf("llama-server answered %d", res.StatusCode)
	}
	return nil
}

// Delete removes a model file from the models directory and returns how many
// bytes that freed. When it is the loaded model, llama-server is stopped
// first: Windows keeps an open file, and elsewhere the space would stay taken
// until the engine ended. It is serialised with Ensure, so a chat can't load
// the model while it is being deleted.
func (m *Manager) Delete(ctx context.Context, name string) (int64, error) {
	m.opMu.Lock()
	defer m.opMu.Unlock()
	path, err := m.ModelPath(name)
	if err != nil {
		return 0, err
	}
	// Any spelling: Windows and macOS open the same file for each of them.
	if strings.EqualFold(m.Current(), name) {
		if _, err := m.unload(ctx); err != nil {
			return 0, err
		}
	}
	fi, err := os.Lstat(path)
	if err != nil {
		return 0, ErrNoSuchModel
	}
	if err := fileuse.Retry(func() error { return os.Remove(path) }); err != nil {
		if fileuse.InUse(err) {
			return 0, ErrModelInUse
		}
		return 0, err
	}
	freed := fi.Size()
	if part, size := PicturePartOf(path); part != "" {
		// Without its model it is of no use. The model is gone, so this only tries.
		if err := fileuse.Retry(func() error { return os.Remove(part) }); err != nil {
			m.cfg.Logf("WARNING: the part of %s for pictures could not be deleted: %v", name, err)
		} else {
			freed += size
		}
	}
	m.cfg.Logf("deleted %s", name)
	return freed, nil
}

// unload is Unload for a caller that holds opMu.
func (m *Manager) unload(ctx context.Context) (string, error) {
	m.mu.Lock()
	if m.closed {
		m.mu.Unlock()
		return "", ErrClosed
	}
	sup, cur := m.sup, m.cur
	m.mu.Unlock()
	if sup == nil {
		return "", nil
	}
	if err := sup.Stop(ctx); err != nil {
		return cur, fmt.Errorf("stopping llama-server: %w", err)
	}
	m.mu.Lock()
	m.sup, m.cur, m.url = nil, "", ""
	m.mu.Unlock()
	m.cfg.Logf("unloaded %s", cur)
	return cur, nil
}

// onExit logs the last lines llama-server printed when it dies unexpectedly,
// so a crash is diagnosable from the daemon log. Normal output is not logged
// (it can be large); only this short tail, only on a crash.
func (m *Manager) onExit(err error, unexpected bool) {
	if !unexpected {
		return
	}
	m.cfg.Logf("llama-server exited unexpectedly (%v); last output:\n%s", err, m.tail.String())
}

// Close stops llama-server, aborting any model load in progress, and waits
// until it is gone (bounded by ctx).
func (m *Manager) Close(ctx context.Context) error {
	m.mu.Lock()
	m.closed = true
	sup := m.sup
	m.mu.Unlock()
	m.closeFn()

	var err error
	if sup != nil {
		err = sup.Stop(ctx)
	}
	// Wait for an in-flight Ensure to notice; it may have started a child.
	locked := make(chan struct{})
	go func() { m.opMu.Lock(); close(locked) }()
	select {
	case <-locked:
		defer m.opMu.Unlock()
	case <-ctx.Done():
		return ctx.Err()
	}
	m.mu.Lock()
	sup = m.sup
	m.cur, m.url = "", ""
	m.mu.Unlock()
	if sup != nil {
		if e := sup.Stop(ctx); err == nil {
			err = e
		}
	}
	m.mu.Lock()
	if m.keyDir != "" {
		os.RemoveAll(m.keyDir)
		m.keyDir = ""
	}
	m.mu.Unlock()
	return err
}

func freePort() (int, error) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return 0, err
	}
	defer l.Close()
	return l.Addr().(*net.TCPAddr).Port, nil
}

// waitReady polls llama-server's /health until it answers 200. llama-server
// answers 503 while the model is still loading. It gives up at once if the
// supervisor has stopped restarting the child (a model that crashes on load
// would otherwise keep a chat request waiting for the whole ReadyWithin).
func waitReady(ctx context.Context, base string, within time.Duration, sup *supervisor.Supervisor) error {
	ctx, cancel := context.WithTimeout(ctx, within)
	defer cancel()
	cl := &http.Client{Timeout: 2 * time.Second}
	var last error
	for {
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet, base+"/health", nil)
		resp, err := cl.Do(req)
		if err == nil {
			resp.Body.Close()
			if resp.StatusCode == http.StatusOK {
				return nil
			}
			last = fmt.Errorf("health status %d", resp.StatusCode)
		} else {
			last = err
		}
		if st := sup.Status(); st.State == supervisor.StateFailed || st.State == supervisor.StateStopped {
			return fmt.Errorf("llama-server is %s (last exit: %s)", st.State, st.LastExit)
		}
		select {
		case <-ctx.Done():
			return fmt.Errorf("%w (last: %v)", ctx.Err(), strings.TrimSpace(fmt.Sprint(last)))
		case <-time.After(100 * time.Millisecond):
		}
	}
}

// tailBuffer keeps the last n lines written to it. It is the child's stdout
// and stderr, so an unbounded log is never held in memory.
type tailBuffer struct {
	mu    sync.Mutex
	n     int
	lines []string
	part  string
}

func newTailBuffer(n int) *tailBuffer { return &tailBuffer{n: n} }

func (t *tailBuffer) Write(p []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	s := t.part + string(p)
	parts := strings.Split(s, "\n")
	t.part = parts[len(parts)-1]
	if len(t.part) > 4096 {
		t.part = t.part[:4096]
	}
	for _, l := range parts[:len(parts)-1] {
		if len(l) > 1024 {
			l = l[:1024] + "..."
		}
		t.lines = append(t.lines, l)
	}
	if over := len(t.lines) - t.n; over > 0 {
		t.lines = append([]string(nil), t.lines[over:]...)
	}
	return len(p), nil
}

func (t *tailBuffer) String() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	out := strings.Join(t.lines, "\n")
	if t.part != "" {
		out += "\n" + t.part
	}
	return out
}
