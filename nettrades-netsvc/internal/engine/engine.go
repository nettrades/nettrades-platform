// =============================================================================
// FILE: nettrades-netsvc/internal/engine/engine.go
// PURPOSE:
//   Owns the llama-server process: which model is loaded, on which loopback
//   port, and whether it is healthy. Everything process-related is delegated
//   to internal/supervisor; this package decides the argument list.
//   llama-server always binds 127.0.0.1 (README-AGENT rule 21); only the
//   daemon's own API is reachable by the Launcher.
//   The model is chosen per request (the OpenAI "model" field) from the local
//   models directory. The daemon never substitutes a different model: an
//   unknown or missing model is an error (STRATEGIC-ROADMAP invariant).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package engine

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/supervisor"
)

// ModelNameRE is the only shape of model file name the daemon will touch. It
// has no path separators, so a name can never escape the models directory.
var ModelNameRE = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.gguf$`)

var (
	ErrBadModelName = errors.New("engine: invalid model name")
	ErrNoSuchModel  = errors.New("engine: model not found")
)

type Model struct {
	Name string `json:"name"`
	Size int64  `json:"size_bytes"`
}

type Config struct {
	ServerBin   string   // path to llama-server
	ModelsDir   string   // directory of .gguf files
	ExtraArgs   []string // e.g. -ngl 99, --ctx-size; appended after ours
	ReadyWithin time.Duration
	Logf        func(string, ...any)
	Super       supervisor.Config // template: Stdout/Stderr/timeouts
}

type Manager struct {
	cfg Config
	mu  sync.Mutex
	sup *supervisor.Supervisor
	cur string
	url string
}

func New(cfg Config) *Manager {
	if cfg.ReadyWithin == 0 {
		cfg.ReadyWithin = 120 * time.Second
	}
	if cfg.Logf == nil {
		cfg.Logf = func(string, ...any) {}
	}
	return &Manager{cfg: cfg}
}

// ModelPath validates name and returns its absolute path inside ModelsDir.
func (m *Manager) ModelPath(name string) (string, error) {
	if !ModelNameRE.MatchString(name) {
		return "", ErrBadModelName
	}
	p := filepath.Join(m.cfg.ModelsDir, name)
	fi, err := os.Stat(p)
	if err != nil || !fi.Mode().IsRegular() {
		return "", ErrNoSuchModel
	}
	return p, nil
}

// Models lists the .gguf files in ModelsDir, sorted by name.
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
		if e.IsDir() || !ModelNameRE.MatchString(e.Name()) {
			continue
		}
		fi, err := e.Info()
		if err != nil || !fi.Mode().IsRegular() {
			continue
		}
		out = append(out, Model{Name: e.Name(), Size: fi.Size()})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// Current is the loaded model name ("" when none).
func (m *Manager) Current() string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.cur
}

func (m *Manager) Status() supervisor.Status {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.sup == nil {
		return supervisor.Status{State: supervisor.StateStopped}
	}
	return m.sup.Status()
}

// Ensure makes sure `model` is loaded and ready and returns llama-server's
// base URL. Calls are serialised: a second request for another model waits
// for the swap rather than racing it.
func (m *Manager) Ensure(ctx context.Context, model string) (string, error) {
	path, err := m.ModelPath(model)
	if err != nil {
		return "", err
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.sup != nil && m.cur == model && m.sup.Status().State == supervisor.StateRunning {
		if err := waitReady(ctx, m.url, m.cfg.ReadyWithin); err == nil {
			return m.url, nil
		}
	}
	port, err := freePort()
	if err != nil {
		return "", err
	}
	args := append([]string{
		"--model", path,
		"--host", "127.0.0.1",
		"--port", strconv.Itoa(port),
		"--alias", model,
	}, m.cfg.ExtraArgs...)

	if m.sup == nil {
		sc := m.cfg.Super
		sc.Path, sc.Args, sc.Logf = m.cfg.ServerBin, args, m.cfg.Logf
		m.sup = supervisor.New(sc)
		// The supervisor outlives this request: its context is Background,
		// and Close() (daemon shutdown) is what stops it.
		if err := m.sup.Start(context.Background()); err != nil {
			m.sup, m.cur, m.url = nil, "", ""
			return "", err
		}
	} else if err := m.sup.Swap(context.Background(), args); err != nil {
		m.cur, m.url = "", ""
		return "", err
	}
	m.cur, m.url = model, "http://127.0.0.1:"+strconv.Itoa(port)
	if err := waitReady(ctx, m.url, m.cfg.ReadyWithin); err != nil {
		return "", fmt.Errorf("llama-server did not become ready for %s: %w", model, err)
	}
	return m.url, nil
}

// Close stops llama-server and waits until it is gone.
func (m *Manager) Close(ctx context.Context) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.sup == nil {
		return nil
	}
	err := m.sup.Stop(ctx)
	m.cur, m.url = "", ""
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
// answers 503 while the model is still loading.
func waitReady(ctx context.Context, base string, within time.Duration) error {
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
		select {
		case <-ctx.Done():
			return fmt.Errorf("%w (last: %v)", ctx.Err(), strings.TrimSpace(fmt.Sprint(last)))
		case <-time.After(100 * time.Millisecond):
		}
	}
}
