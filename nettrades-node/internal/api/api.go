// =============================================================================
// FILE: nettrades-node/internal/api/api.go
// PURPOSE:
//   The Node daemon's local HTTP API for the Launcher (issue #70, ADR-030).
//
//     GET  /health                 no auth; liveness only
//     GET  /v1/gpus                GPU / VRAM telemetry
//     GET  /v1/models              downloaded models (OpenAI list shape)
//     POST /v1/models/download     start a model download (202 + job id)
//     GET  /v1/models/download     every download, with the space left on
//                                  the models drive
//     GET  /v1/models/download/{id}  one download's progress
//     GET  /v1/models/coordinator    the models that the Coordinator has for
//                                    this NODE (#617); 409 on a NODE alone
//     POST /v1/models/download/{id}/pause    stop it, keep what arrived
//     POST /v1/models/download/{id}/resume   continue it
//     DELETE /v1/models/download/{id}        stop it, delete what arrived
//                                  (starting and continuing are 403 when the
//                                  organisation's model source is cache
//                                  only, #310)
//     DELETE /v1/models/{name}     delete a downloaded model; it is stopped
//                                  first when it is the loaded one
//     GET  /v1/models/fit?model=   the memory check for a model, without
//                                  loading it (#102); a load it refuses
//                                  answers 409 with the same figures
//     GET  /v1/model-settings/{name}  what the person chose for a model, and
//                                  between which values (model_settings.go,
//                                  #296)
//     PUT  /v1/model-settings/{name}  choose it; it counts from the next
//                                  question on
//     GET, PUT, DELETE /v1/presets[/{id}]  instructions that the person saved
//                                  for conversations (presets.go, #296)
//     POST /v1/chat/completions    OpenAI Chat Completions, forwarded to llama-server
//     POST /v1/responses           OpenAI Responses, forwarded (#184)
//     POST /v1/messages            Anthropic Messages, forwarded (#184)
//     POST /v1/messages/count_tokens
//                                  Each format answers 404 when switched off
//                                  (internal/policy: local settings and, for an
//                                  enrolled NODE, the Coordinator's policy)
//     GET  /v1/policy              operational mode and API formats in force,
//                                  the local settings and the organisation's
//     PUT  /v1/policy              change the local settings: a merge patch,
//                                  so only the fields named change (null
//                                  removes a local limit); 409 when it
//                                  loosens the Coordinator's policy
//     POST /v1/shutdown            graceful stop of daemon and llama-server
//     GET  /v1/wireguard           tunnel status
//     POST /v1/wireguard/install   validate + write config, install, start
//     POST /v1/wireguard/{start,stop,uninstall}
//     GET  /v1/keys                application keys (no secrets), #178
//     POST /v1/keys                create one; the key is in this answer only
//     DELETE /v1/keys/{id}         revoke one
//     GET  /v1/conversations       the saved conversations, #9 (conversations.go)
//     GET  /v1/conversations/{id}  one with its messages
//     PUT  /v1/conversations/{id}  save its messages from a place on
//     DELETE /v1/conversations/{id}  delete one, for good
//     DELETE /v1/conversations     delete all of them, for good
//     GET  /v1/agent               the assistant's tools: whether they can be
//                                  used, and the folders they may look into
//     PUT  /v1/agent               choose the folders (agent.go, #645)
//     GET  /v1/agent/calls         the record of what the tools did
//     GET  /v1/documents           the documents for the assistant, and the
//                                  other routes of documents.go (#647)
//     GET  /v1/selling/eligibility whether this computer can be sold on the
//                                  marketplace, and why not (issue #214)
//     anything else                404 JSON (after the token check)
//
//   WireGuard replaced the old Windows named-pipe channel (which never worked:
//   Go cannot listen on \\.\pipe\ with net.Listen("unix", ...)). It is only
//   available where the daemon has a WireGuard backend (Windows, Linux and macOS) and
//   answers 501 elsewhere. Changing a tunnel needs administrator rights, so it
//   works when the daemon runs as the Windows service, or as root on Linux.
//   Without them, Linux answers 403 with the command to run.
//
//   Security:
//     - Listen() refuses any address that is not a loopback IP, so the API can
//       never be bound to 0.0.0.0 by mistake.
//     - Every /v1 route needs "Authorization: Bearer <token>" (constant-time
//       compare). Default-deny: the token check wraps the whole mux and only
//       /health is exempt.
//     - Application keys (internal/appkeys, issue #178) are accepted on the
//       inference routes (inference scope: chat completions, responses,
//       messages) and GET /v1/models (models:read). On any other route a
//       valid key gets 403, so keys never reach administration (downloads,
//       shutdown, WireGuard, the policy, the keys themselves). An unknown,
//       revoked or expired key gets 401. The credential comes from
//       "Authorization: Bearer" or, as Anthropic's SDKs send it, "x-api-key".
//     - Inference is forwarded only to the local engine on a loopback
//       address; the engine never sees the client's credential.
//     - Requests with an Origin header are refused: the Launcher's main
//       process does not send one, a web page in a browser does. Together with
//       the Host check this blocks CSRF and DNS rebinding against localhost.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package api

import (
	"bytes"
	"cmp"
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/admission"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/agent"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/embedder"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/giveback"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/selling"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/supervisor"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/turns"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgconf"
)

const maxChatBody = 64 << 20 // images are base64 inside the JSON

// Engine is what the API needs from internal/engine (an interface so tests
// can substitute a fake).
type Engine interface {
	Models() ([]engine.Model, error)
	Current() string
	Ensure(ctx context.Context, model string) (string, error)
	Unload(ctx context.Context) (string, error) // stop the loaded model; "" if none
	Delete(ctx context.Context, model string) (int64, error)
	Status() supervisor.Status
	UpstreamKey() string // bearer token llama-server requires
}

// Downloads is what the API needs from internal/models.
type Downloads interface {
	Start(ctx context.Context, req models.Request) (models.Job, error)
	Get(id string) (models.Job, bool)
	List() []models.Job
	Pause(ctx context.Context, id string) (models.Job, error)
	Resume(ctx context.Context, id string) (models.Job, error)
	Remove(ctx context.Context, id string) error
	Free() int64 // bytes left on the models drive; -1 when not known
	// Offers are the models that the Coordinator has for this NODE.
	Offers(ctx context.Context) ([]coordlink.Model, error)
	Connected() bool // whether there is a Coordinator to ask
}

// ErrNeedsAdministrator: the daemon runs without the rights for this. The
// error's text has the command that does it. The answer is 403.
var ErrNeedsAdministrator = errors.New("this needs administrator rights")

func writeWireGuardErr(w http.ResponseWriter, err error) {
	code := http.StatusInternalServerError
	if errors.Is(err, ErrNeedsAdministrator) {
		code = http.StatusForbidden
	}
	writeErr(w, code, err.Error())
}

// WireGuard is the tunnel backend. nil means "not available on this OS".
type WireGuard interface {
	Status() (any, error)
	Install(cfg wgconf.Config) error
	Start() error
	Stop() error
	Uninstall() error
}

// Keys is what the API needs from internal/appkeys.
type Keys interface {
	Create(name string, scopes []string, expires *time.Time) (string, appkeys.Key, error)
	Verify(presented, scope string) (appkeys.Key, error)
	List() []appkeys.Key
	Revoke(id string) error
}

// Meaning is what the API needs from internal/embedder.
type Meaning interface {
	Status() embedder.Status
	Get(ctx context.Context, site string) error
	Remove(ctx context.Context) error
}

type Deps struct {
	Token string
	// Keys holds the application keys. nil: keys are never accepted, and
	// the key routes answer 501.
	Keys Keys
	// Conversations are the saved ones. nil: the database can't be used, and
	// their routes answer 503.
	Conversations Conversations
	Version       string
	Engine        Engine
	Downloads     Downloads
	GPUs          func(ctx context.Context) gpu.Result
	WireGuard     WireGuard
	// HealthInfo is merged into GET /health (no secrets: e.g. token_backend,
	// service mode, ready_within_seconds).
	HealthInfo map[string]any
	// HealthDynamic, if set, is called per request and merged too (e.g. the
	// engine preflight result, which arrives after startup).
	HealthDynamic func() map[string]any
	Shutdown      func() // called after /v1/shutdown has answered
	// Selling answers GET /v1/selling/eligibility (selling.Check in the
	// daemon). nil means the daemon can't check, and the answer is "no".
	Selling func(ctx context.Context) selling.Decision
	// SellingTimeout bounds that check; 0 means sellingCheckTimeout.
	SellingTimeout time.Duration
	// BaseCtx bounds background work started by requests (downloads).
	BaseCtx context.Context
	// Policy holds the local settings and the Coordinator's policy (#184).
	// nil: only Chat Completions is served, and /v1/policy answers 501.
	Policy *policy.Store
	// Agent runs requests that ask for the NODE's own tools (#645). nil:
	// they are answered 503.
	Agent *agent.Runner
	// Meaning is the model that finds documents by meaning (#647). nil: they
	// are found by their words only.
	Meaning Meaning
	// ModelAllowed says whether the organisation's rule allows a model, and
	// false for known while its file is still being read (#616). nil: every
	// model is allowed.
	ModelAllowed func(name string) (allowed, known bool)
	// ModelSettings keeps what the person chose for each model (#296). nil:
	// nothing can be chosen.
	ModelSettings ModelSettings
	// Presets are the instructions that the person saved (#296). nil: none
	// can be saved.
	Presets Presets
	// Idle, if set, is told how long nobody touched keyboard or mouse, and by
	// which program (#173, internal/presence).
	Idle func(idle time.Duration, pid int)
	// SettingsChanged, if set, is called after a person changed the local
	// settings.
	SettingsChanged func()
	// Now is the clock for the policy; nil means time.Now.
	Now func() time.Time
	// Begin is called before the model of a request is loaded, and done when
	// the request has ended (internal/giveback). model is the one that gave
	// its memory back since the last request. nil: nothing is counted.
	Begin func(ctx context.Context) (model string, done func(), err error)
	// Fit runs the memory check for a model without loading it (#102):
	// GET /v1/models/fit. nil: the route answers 501.
	Fit func(ctx context.Context, model string) (admission.Result, error)
}

type Server struct {
	d     Deps
	turns turns.Desk // who asks the model next (#296)
}

func New(d Deps) http.Handler {
	if d.BaseCtx == nil {
		d.BaseCtx = context.Background()
	}
	if d.Now == nil {
		d.Now = time.Now
	}
	s := &Server{d: d}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", s.health)
	mux.HandleFunc("GET /v1/gpus", s.gpus)
	mux.HandleFunc("GET /v1/models", s.models)
	mux.HandleFunc("POST /v1/models/download", s.download)
	mux.HandleFunc("GET /v1/models/download", s.downloads)
	mux.HandleFunc("GET /v1/models/download/{id}", s.downloadStatus)
	mux.HandleFunc("GET /v1/models/coordinator", s.offers)
	mux.HandleFunc("POST /v1/models/download/{id}/pause", s.pauseDownload)
	mux.HandleFunc("POST /v1/models/download/{id}/resume", s.resumeDownload)
	mux.HandleFunc("DELETE /v1/models/download/{id}", s.removeDownload)
	mux.HandleFunc("DELETE /v1/models/{name}", s.deleteModel)
	mux.HandleFunc("POST /v1/models/unload", s.unload)
	mux.HandleFunc("GET /v1/models/fit", s.fit)
	mux.HandleFunc("GET /v1/model-settings/{name}", s.getModelSettings)
	mux.HandleFunc("PUT /v1/model-settings/{name}", s.putModelSettings)
	mux.HandleFunc("POST /v1/chat/completions", s.chat)
	mux.HandleFunc("POST /v1/responses", s.chat)
	mux.HandleFunc("POST /v1/messages", s.chat)
	mux.HandleFunc("POST /v1/messages/count_tokens", s.chat)
	mux.HandleFunc("GET /v1/policy", s.getPolicy)
	mux.HandleFunc("PUT /v1/policy", s.putPolicy)
	mux.HandleFunc("PUT /v1/idle", s.putIdle)
	mux.HandleFunc("POST /v1/shutdown", s.shutdown)
	mux.HandleFunc("GET /v1/wireguard", s.wgStatus)
	mux.HandleFunc("POST /v1/wireguard/install", s.wgInstall)
	mux.HandleFunc("POST /v1/wireguard/{action}", s.wgAction)
	mux.HandleFunc("GET /v1/keys", s.listKeys)
	mux.HandleFunc("POST /v1/keys", s.createKey)
	mux.HandleFunc("DELETE /v1/keys/{id}", s.revokeKey)
	mux.HandleFunc("GET /v1/conversations", s.listConversations)
	mux.HandleFunc("DELETE /v1/conversations", s.deleteConversations)
	mux.HandleFunc("GET /v1/conversations/{id}", s.getConversation)
	mux.HandleFunc("PUT /v1/conversations/{id}", s.saveConversation)
	mux.HandleFunc("DELETE /v1/conversations/{id}", s.deleteConversation)
	mux.HandleFunc("GET /v1/presets", s.listPresets)
	mux.HandleFunc("PUT /v1/presets/{id}", s.putPreset)
	mux.HandleFunc("DELETE /v1/presets/{id}", s.deletePreset)
	mux.HandleFunc("GET /v1/documents", s.listDocuments)
	mux.HandleFunc("POST /v1/documents", s.addDocument)
	mux.HandleFunc("POST /v1/documents/read", s.readDocument)
	mux.HandleFunc("POST /v1/documents/meaning", s.getMeaning)
	mux.HandleFunc("DELETE /v1/documents/meaning", s.removeMeaning)
	mux.HandleFunc("DELETE /v1/documents/{id}", s.removeDocument)
	mux.HandleFunc("GET /v1/documents/{id}/passages/{number}", s.documentPassage)
	mux.HandleFunc("POST /v1/documents/search", s.searchDocuments)
	mux.HandleFunc("GET /v1/agent", s.agentState)
	mux.HandleFunc("PUT /v1/agent", s.agentFolders)
	mux.HandleFunc("GET /v1/agent/calls", s.agentCalls)
	mux.HandleFunc("GET /v1/agent/questions", s.agentQuestions)
	mux.HandleFunc("GET /v1/agent/servers", s.agentServers)
	mux.HandleFunc("PUT /v1/agent/servers/{name}", s.putAgentServer)
	mux.HandleFunc("DELETE /v1/agent/servers/{name}", s.removeAgentServer)
	mux.HandleFunc("POST /v1/agent/servers/{name}/check", s.checkAgentServer)
	mux.HandleFunc("POST /v1/agent/servers/{name}/approve", s.approveAgentServer)
	mux.HandleFunc("PUT /v1/agent/servers/{name}/use", s.useAgentServer)
	mux.HandleFunc("POST /v1/agent/questions/{id}", s.agentAnswer)
	mux.HandleFunc("GET /v1/selling/eligibility", s.sellingEligibility)
	mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
		writeErr(w, http.StatusNotFound, "no such endpoint")
	})
	return s.guard(mux)
}

// Listen binds addr, which must be a loopback IP literal (or "localhost").
func Listen(addr string) (net.Listener, error) {
	host, _, err := net.SplitHostPort(addr)
	if err != nil {
		return nil, fmt.Errorf("api: bad listen address %q: %w", addr, err)
	}
	if host == "localhost" {
		host = "127.0.0.1"
		_, port, _ := net.SplitHostPort(addr)
		addr = net.JoinHostPort(host, port)
	}
	ip := net.ParseIP(host)
	if ip == nil || !ip.IsLoopback() {
		return nil, fmt.Errorf("api: refusing to listen on %q: only loopback addresses are allowed", host)
	}
	return net.Listen("tcp", addr)
}

func (s *Server) guard(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Origin") != "" {
			writeErr(w, http.StatusForbidden, "browser-originated requests are not allowed")
			return
		}
		if !loopbackHost(r.Host) {
			writeErr(w, http.StatusForbidden, "bad Host header")
			return
		}
		if r.URL.Path != "/health" {
			presented, ok := credential(r)
			if !ok {
				w.Header().Set("WWW-Authenticate", "Bearer")
				writeErr(w, http.StatusUnauthorized, "missing or invalid token")
				return
			}
			if subtle.ConstantTimeCompare([]byte(presented), []byte(s.d.Token)) != 1 {
				// Not the Launcher's token: an application key, or nothing.
				key, code, msg := s.checkKey(presented, r)
				if code != 0 {
					if code == http.StatusUnauthorized {
						w.Header().Set("WWW-Authenticate", "Bearer")
					}
					writeErr(w, code, msg)
					return
				}
				r = r.WithContext(context.WithValue(r.Context(), keyOf{}, key))
			}
		}
		next.ServeHTTP(w, r)
	})
}

// keyScopes are the only routes an application key can use, and the scope
// each needs. The match is exact, so /v1/models/download isn't covered by
// GET /v1/models.
var keyScopes = map[string]string{
	"POST /v1/chat/completions":      appkeys.ScopeInference,
	"POST /v1/responses":             appkeys.ScopeInference,
	"POST /v1/messages":              appkeys.ScopeInference,
	"POST /v1/messages/count_tokens": appkeys.ScopeInference,
	"GET /v1/models":                 appkeys.ScopeModelsRead,
}

// credential is the presented token or key: "Authorization: Bearer <x>",
// or "x-api-key: <x>" as Anthropic's SDKs send it (#184).
func credential(r *http.Request) (string, bool) {
	const p = "Bearer "
	if h := r.Header.Get("Authorization"); strings.HasPrefix(h, p) && len(h) > len(p) {
		return h[len(p):], true
	}
	if k := r.Header.Get("X-Api-Key"); k != "" {
		return k, true
	}
	return "", false
}

// checkKey decides a request that didn't carry the Launcher's token. It
// returns 0 when an application key allows the request, 401 when there is
// no valid key, and 403 when a valid key doesn't allow this route.
func (s *Server) checkKey(presented string, r *http.Request) (appkeys.Key, int, string) {
	if s.d.Keys == nil || !strings.HasPrefix(presented, appkeys.Prefix) {
		return appkeys.Key{}, http.StatusUnauthorized, "missing or invalid token"
	}
	// A route outside keyScopes gets scope "": no key holds it, so a valid
	// key ends in ErrScope (403) and an invalid one in ErrInvalid (401).
	scope := keyScopes[r.Method+" "+r.URL.Path]
	key, err := s.d.Keys.Verify(presented, scope)
	switch {
	case err == nil:
		return key, 0, ""
	case errors.Is(err, appkeys.ErrScope):
		return key, http.StatusForbidden, "this application key doesn't allow this request"
	default:
		return key, http.StatusUnauthorized, "missing or invalid token"
	}
}

func loopbackHost(hostport string) bool {
	h := hostport
	if hh, _, err := net.SplitHostPort(hostport); err == nil {
		h = hh
	}
	h = strings.Trim(h, "[]")
	if h == "localhost" {
		return true
	}
	ip := net.ParseIP(h)
	return ip != nil && ip.IsLoopback()
}

func (s *Server) health(w http.ResponseWriter, _ *http.Request) {
	out := map[string]any{}
	for k, v := range s.d.HealthInfo {
		out[k] = v
	}
	if s.d.HealthDynamic != nil {
		for k, v := range s.d.HealthDynamic() {
			out[k] = v
		}
	}
	out["status"], out["version"] = "ok", s.d.Version
	out["engine"], out["model"] = s.d.Engine.Status(), s.d.Engine.Current()
	writeJSON(w, http.StatusOK, out)
}

func (s *Server) gpus(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, s.d.GPUs(r.Context()))
}

// listKeys answers the application keys: names, scopes, last 4 characters,
// dates. Never a key or its hash.
func (s *Server) listKeys(w http.ResponseWriter, _ *http.Request) {
	if s.d.Keys == nil {
		writeErr(w, http.StatusNotImplemented, "application keys are not available")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"keys": s.d.Keys.List()})
}

// createKey makes a key. The key itself is in this answer only; the
// Launcher shows it once. Body: {"name", "scopes", "expires_at"?}.
func (s *Server) createKey(w http.ResponseWriter, r *http.Request) {
	if s.d.Keys == nil {
		writeErr(w, http.StatusNotImplemented, "application keys are not available")
		return
	}
	var req struct {
		Name      string     `json:"name"`
		Scopes    []string   `json:"scopes"`
		ExpiresAt *time.Time `json:"expires_at"`
	}
	dec := json.NewDecoder(io.LimitReader(r.Body, 4<<10))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, "bad request body: "+err.Error())
		return
	}
	if req.ExpiresAt != nil && !req.ExpiresAt.After(time.Now()) {
		writeErr(w, http.StatusBadRequest, "expires_at must be in the future")
		return
	}
	plain, info, err := s.d.Keys.Create(req.Name, req.Scopes, req.ExpiresAt)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusCreated, map[string]any{"key": plain, "info": info})
}

// revokeKey deletes a key; it stops working at once.
func (s *Server) revokeKey(w http.ResponseWriter, r *http.Request) {
	if s.d.Keys == nil {
		writeErr(w, http.StatusNotImplemented, "application keys are not available")
		return
	}
	switch err := s.d.Keys.Revoke(r.PathValue("id")); {
	case err == nil:
		w.WriteHeader(http.StatusNoContent)
	case errors.Is(err, appkeys.ErrNotFound):
		writeErr(w, http.StatusNotFound, "no such key")
	default:
		writeErr(w, http.StatusInternalServerError, err.Error())
	}
}

// sellingCheckTimeout bounds GET /v1/selling/eligibility. The check runs GPU
// detection (up to 8 s) and `runsc nvproxy list-supported-drivers` (up to
// 10 s), so this leaves a margin.
const sellingCheckTimeout = 25 * time.Second

// sellingEligibility answers whether this computer can be sold on the
// marketplace, and every reason why not (issue #214). It only reads: it
// changes nothing on the computer and starts nothing. The answer is always
// 200 with {"can_sell": bool, "supported": bool, "reasons": [...]}, so the
// Launcher can show the reasons. supported false (a technology limit, such
// as Windows or a GPU gVisor can't sandbox) means the Launcher greys selling
// out. A check that can't finish answers can_sell false, supported false.
func (s *Server) sellingEligibility(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, s.checkSelling(r.Context()))
}

// checkSelling runs the check and fails closed: no check wired, a panic in
// the check, or a check that doesn't finish in time all answer "no" with a
// check_failed reason. The check runs in its own goroutine so a check that
// ignores its context can't hold the request past the timeout.
func (s *Server) checkSelling(parent context.Context) selling.Decision {
	if s.d.Selling == nil {
		return selling.CheckFailed("This daemon can't check whether the computer can be sold.")
	}
	timeout := s.d.SellingTimeout
	if timeout <= 0 {
		timeout = sellingCheckTimeout
	}
	ctx, cancel := context.WithTimeout(parent, timeout)
	defer cancel()
	// Buffered, so a check that finishes after the timeout never blocks.
	done := make(chan selling.Decision, 1)
	go func() {
		defer func() {
			if recover() != nil {
				done <- selling.CheckFailed("The check failed, so the computer counts as not sellable.")
			}
		}()
		done <- s.d.Selling(ctx)
	}()
	select {
	case d := <-done:
		return d
	case <-ctx.Done():
		return selling.CheckFailed("The check didn't finish in time, so the computer counts as not sellable.")
	}
}

func (s *Server) models(w http.ResponseWriter, r *http.Request) {
	ms, err := s.d.Engine.Models()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	data := make([]map[string]any, 0, len(ms))
	for _, m := range ms {
		item := map[string]any{
			"id": m.Name, "object": "model", "owned_by": "nettrades", "size_bytes": m.Size,
			// #184: for editors choosing which models agent mode may use.
			"capabilities": map[string]bool{"tool_calling": m.ToolCalls, "vision": m.Vision},
		}
		if m.ContextLength > 0 {
			item["context_length"] = s.contextInForce(r.Context(), m)
		}
		if m.Thinking != "" {
			item["thinking"] = m.Thinking // what it does when a request doesn't say
		}
		if s.d.ModelAllowed != nil {
			if allowed, known := s.d.ModelAllowed(m.Name); known {
				item["allowed"] = allowed
			}
		}
		data = append(data, item)
	}
	writeJSON(w, http.StatusOK, map[string]any{"object": "list", "data": data})
}

// unload stops the loaded model and frees its memory. 200 with
// {"unloaded": "<model>"} or {"unloaded": null} when nothing was loaded.
func (s *Server) unload(w http.ResponseWriter, r *http.Request) {
	name, err := s.d.Engine.Unload(r.Context())
	switch {
	case errors.Is(err, engine.ErrClosed):
		writeErr(w, http.StatusServiceUnavailable, "daemon is shutting down")
		return
	case err != nil:
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	var unloaded any
	if name != "" {
		unloaded = name
	}
	writeJSON(w, http.StatusOK, map[string]any{"unloaded": unloaded})
}

func (s *Server) download(w http.ResponseWriter, r *http.Request) {
	var req models.Request
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<16))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body: "+err.Error())
		return
	}
	if s.internetOff() && s.d.Downloads.Connected() && req.SHA256 != "" {
		// Only from the Coordinator (#617), wherever else the file is.
		req.URL, req.Coordinator = "", true
	}
	if !req.Coordinator && s.downloadsOff(w) {
		return
	}
	// A model that could never be started isn't worth the wait (#616).
	if rule := s.effective().OwnModels; !rule.Allows(req.SHA256) {
		writeNotAllowed(w, rule.Refusal())
		return
	}
	// Background ctx: the download must outlive this HTTP request.
	job, err := s.d.Downloads.Start(s.d.BaseCtx, req)
	if errors.Is(err, models.ErrNoCoordinator) {
		writeErr(w, http.StatusConflict, err.Error())
		return
	}
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusAccepted, job)
}

// downloadsOff answers 403, and true, when the organisation gets models only
// from its Coordinator's cache.
//
// #310: with cache only, nothing is downloaded from the internet, whoever
// asks: the Launcher checks too, but this check holds for any caller with the
// daemon token. A download with a SHA-256 comes from the Coordinator then
// (#617), when there is one; internal/models keeps it from the internet, also
// when it is continued. Catalogue versus internet is
// checked in the Launcher, which holds the catalogue.
func (s *Server) downloadsOff(w http.ResponseWriter) bool {
	if !s.internetOff() {
		return false
	}
	writeErr(w, http.StatusForbidden, "your organisation gets models only from its Coordinator's model cache: downloads from the internet are switched off on this computer")
	return true
}

func (s *Server) internetOff() bool { return s.effective().ModelSource == policy.SourceCache }

// offers lists the models that the Coordinator has for this NODE.
func (s *Server) offers(w http.ResponseWriter, r *http.Request) {
	found, err := s.d.Downloads.Offers(r.Context())
	switch {
	case errors.Is(err, models.ErrNoCoordinator):
		writeErr(w, http.StatusConflict, err.Error())
	case err != nil:
		writeErr(w, http.StatusBadGateway, err.Error())
	default:
		if found == nil {
			found = []coordlink.Model{}
		}
		writeJSON(w, http.StatusOK, map[string]any{"models": found})
	}
}

func (s *Server) downloads(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"downloads": s.d.Downloads.List(), "free_bytes": s.d.Downloads.Free(),
	})
}

func (s *Server) pauseDownload(w http.ResponseWriter, r *http.Request) {
	j, err := s.d.Downloads.Pause(r.Context(), r.PathValue("id"))
	if err != nil {
		writeDownloadErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, j)
}

func (s *Server) resumeDownload(w http.ResponseWriter, r *http.Request) {
	if !s.d.Downloads.Connected() && s.downloadsOff(w) {
		return
	}
	j, err := s.d.Downloads.Resume(s.d.BaseCtx, r.PathValue("id"))
	if err != nil {
		writeDownloadErr(w, err)
		return
	}
	writeJSON(w, http.StatusAccepted, j)
}

func (s *Server) removeDownload(w http.ResponseWriter, r *http.Request) {
	if err := s.d.Downloads.Remove(r.Context(), r.PathValue("id")); err != nil {
		writeDownloadErr(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func writeDownloadErr(w http.ResponseWriter, err error) {
	code := http.StatusConflict
	if errors.Is(err, models.ErrNoSuchDownload) {
		code = http.StatusNotFound
	}
	writeErr(w, code, err.Error())
}

// deleteModel removes a downloaded model: 200 with what that freed.
func (s *Server) deleteModel(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("name")
	freed, err := s.d.Engine.Delete(r.Context(), name)
	switch {
	case err == nil:
		s.forgetModelSettings(r.Context(), name)
		writeJSON(w, http.StatusOK, map[string]any{"deleted": name, "freed_bytes": freed})
	case errors.Is(err, engine.ErrBadModelName), errors.Is(err, engine.ErrNoSuchModel):
		writeErr(w, http.StatusNotFound, "no such model")
	case errors.Is(err, engine.ErrModelInUse):
		writeErr(w, http.StatusConflict, "another program is using this model file: close it, then try again")
	case errors.Is(err, engine.ErrClosed):
		writeErr(w, http.StatusServiceUnavailable, "daemon is shutting down")
	default:
		writeErr(w, http.StatusInternalServerError, err.Error())
	}
}

func (s *Server) downloadStatus(w http.ResponseWriter, r *http.Request) {
	j, ok := s.d.Downloads.Get(r.PathValue("id"))
	if !ok {
		writeErr(w, http.StatusNotFound, "no such download")
		return
	}
	writeJSON(w, http.StatusOK, j)
}

// effective is the policy in force for this request. Without a store, the
// defaults: 100% Sovereign AI and Chat Completions only.
func (s *Server) effective() policy.Effective {
	if s.d.Policy == nil {
		return policy.Combine(policy.DefaultSettings(), false, nil, s.d.Now())
	}
	return s.d.Policy.Effective(s.d.Now())
}

// getPolicy answers what is in force, the local settings and, for an
// enrolled NODE, the organisation's values (shown greyed out).
func (s *Server) getPolicy(w http.ResponseWriter, _ *http.Request) {
	if s.d.Policy == nil {
		writeErr(w, http.StatusNotImplemented, "the policy is not available")
		return
	}
	writeJSON(w, http.StatusOK, s.effective())
}

// putIdle takes the time without keyboard and mouse from the Launcher, which
// runs at the person's screen (#173). It is for one decision of the NODE: no
// answer, no log and no file has it.
func (s *Server) putIdle(w http.ResponseWriter, r *http.Request) {
	var said struct {
		Seconds int `json:"seconds"`
		Pid     int `json:"pid"`
	}
	err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<10)).Decode(&said)
	if err != nil || said.Seconds < 0 || said.Pid <= 0 {
		writeErr(w, http.StatusBadRequest, "seconds and pid are whole numbers")
		return
	}
	if s.d.Idle != nil {
		// A day is as good as a year, and can't overflow.
		s.d.Idle(time.Duration(min(said.Seconds, 86400))*time.Second, said.Pid)
	}
	w.WriteHeader(http.StatusNoContent)
}

// putPolicy changes the local settings. 409 when a value is looser than the
// Coordinator's policy: the organisation has the last say.
func (s *Server) putPolicy(w http.ResponseWriter, r *http.Request) {
	if s.d.Policy == nil {
		writeErr(w, http.StatusNotImplemented, "the policy is not available")
		return
	}
	// The body is a merge patch (policy.Patch): it changes only the fields
	// it names, so the Launcher and scripts can change one setting without
	// resending, or resetting, the others. One JSON value and nothing after.
	var patch policy.Patch
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4<<10))
	if err := dec.Decode(&patch); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body: "+err.Error())
		return
	}
	if dec.More() {
		writeErr(w, http.StatusBadRequest, "invalid JSON body: one JSON object expected")
		return
	}
	switch err := s.d.Policy.Apply(patch); {
	case err == nil:
	case errors.Is(err, policy.ErrSetByOrganisation):
		writeErr(w, http.StatusConflict, err.Error())
		return
	default:
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	if s.d.SettingsChanged != nil {
		s.d.SettingsChanged()
	}
	writeJSON(w, http.StatusOK, s.effective())
}

// fit answers whether a model can be loaded now, with the figures (#102).
// It loads nothing; the same check runs again when the model is loaded.
func (s *Server) fit(w http.ResponseWriter, r *http.Request) {
	if s.d.Fit == nil {
		writeErr(w, http.StatusNotImplemented, "the memory check is not available")
		return
	}
	model := r.URL.Query().Get("model")
	if model == "" {
		writeErr(w, http.StatusBadRequest, "send ?model= with a name from GET /v1/models")
		return
	}
	res, err := s.d.Fit(r.Context(), model)
	switch {
	case errors.Is(err, engine.ErrBadModelName):
		writeErr(w, http.StatusBadRequest, "invalid model name")
	case errors.Is(err, engine.ErrNoSuchModel):
		s.noSuchModel(w, model)
	case err != nil:
		writeErr(w, http.StatusInternalServerError, err.Error())
	default:
		writeJSON(w, http.StatusOK, res)
	}
}

// loopbackURL reports whether u points at a loopback address: the only
// place inference is forwarded to.
func loopbackURL(u *url.URL) bool {
	h := u.Hostname()
	if h == "localhost" {
		return true
	}
	ip := net.ParseIP(h)
	return ip != nil && ip.IsLoopback()
}

// chat forwards an inference request in any of the API formats (Chat
// Completions, Responses, Messages) to the local engine, which serves all
// three. The format must be switched on.
// refusePaused refuses a program while the person has paused NETTRADES: it
// would start the model again. A question of the person themself is answered.
func (s *Server) refusePaused(w http.ResponseWriter, r *http.Request) bool {
	until := s.effective().PausedUntil
	if _, other := program(r); !other || until == "" {
		return false
	}
	msg := "NETTRADES is paused on this computer until somebody continues it in the Launcher"
	if end, err := time.Parse(time.RFC3339, until); err == nil {
		msg = "NETTRADES is paused on this computer until " + end.Local().Format("2 January, 15:04")
		w.Header().Set("Retry-After", strconv.Itoa(int(end.Sub(s.d.Now()).Seconds())+1))
	}
	writeErr(w, http.StatusServiceUnavailable, msg)
	return true
}

func (s *Server) chat(w http.ResponseWriter, r *http.Request) {
	if s.refusePaused(w, r) {
		return
	}
	// The formats are for programs. The Launcher's chat with the NODE's own
	// tools uses this one whatever they are.
	allows := s.effective().Formats.Allows(policy.FormatForPath(r.URL.Path))
	if _, program := program(r); !allows && (program || r.URL.Path != "/v1/responses") {
		writeErr(w, http.StatusNotFound, "this API format is switched off on this NODE")
		return
	}
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxChatBody))
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeErr(w, http.StatusRequestEntityTooLarge, "request body too large")
			return
		}
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	var probe struct {
		Model string `json:"model"`
	}
	if err := json.Unmarshal(body, &probe); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body: "+err.Error())
		return
	}
	var tools *agent.Request
	if r.URL.Path == "/v1/responses" {
		if tools, err = agent.Parse(body, s.serverNames(r)...); err != nil {
			writeErr(w, http.StatusBadRequest, err.Error())
			return
		}
		if tools == nil && !allows {
			writeErr(w, http.StatusNotFound, "this API format is switched off on this NODE")
			return
		}
		if tools != nil && !s.mayUseTools(w, r, tools) {
			return
		}
	}
	before := ""
	if s.d.Begin != nil {
		var done func()
		if before, done, err = s.d.Begin(r.Context()); err != nil {
			if hot, ok := errors.AsType[*giveback.TooHotError](err); ok {
				w.Header().Set("Retry-After", "30")
				writeErr(w, http.StatusServiceUnavailable, hot.Error())
			}
			return // or the caller has gone
		}
		defer done()
	}
	model := probe.Model
	if model == "" {
		model = cmp.Or(s.d.Engine.Current(), before)
	}
	if model == "" {
		writeErr(w, http.StatusConflict, "no model loaded: send a \"model\" from GET /v1/models")
		return
	}
	if tools != nil && !s.canUseTools(model) {
		writeErr(w, http.StatusBadRequest, "this model can't use tools; choose one that can")
		return
	}
	// A model that isn't here needs no turn: Ensure says so and changes nothing.
	if s.hasModel(model) {
		who := turns.Person
		if k, ok := program(r); ok {
			who = k.ID
		}
		done, err := s.turns.Take(r.Context(), who, model)
		if errors.Is(err, turns.ErrTooMany) {
			w.Header().Set("Retry-After", "5")
			writeErr(w, http.StatusTooManyRequests, err.Error())
			return
		}
		if err != nil {
			return // the caller has gone
		}
		defer done()
	}
	base, err := s.d.Engine.Ensure(r.Context(), model)
	var refused *admission.RefusedError
	switch {
	case errors.As(err, &refused):
		// The memory check (#102): the figures go with the answer, so the
		// Launcher and applications can say what to do.
		writeJSON(w, http.StatusConflict, map[string]any{
			"error": map[string]any{
				"message": refused.Error(), "code": http.StatusConflict, "type": "insufficient_memory",
			},
			"memory": refused.Result,
		})
		return
	case errors.Is(err, engine.ErrBadModelName):
		writeErr(w, http.StatusBadRequest, "invalid model name")
		return
	case errors.Is(err, engine.ErrNotAllowed):
		writeNotAllowed(w, s.effective().OwnModels.Refusal())
		return
	case errors.Is(err, engine.ErrEngineUnusable):
		writeErr(w, http.StatusServiceUnavailable, err.Error())
		return
	case errors.Is(err, engine.ErrClosed):
		writeErr(w, http.StatusServiceUnavailable, "daemon is shutting down")
		return
	case errors.Is(err, engine.ErrNoSuchModel):
		// Never substitute another model: say it is missing.
		s.noSuchModel(w, model)
		return
	case err != nil:
		writeErr(w, http.StatusBadGateway, err.Error())
		return
	}
	target, err := url.Parse(base)
	if err != nil || !loopbackURL(target) {
		// Never anything but the local engine: nothing leaves this computer.
		writeErr(w, http.StatusBadGateway, "the local engine is not on a loopback address")
		return
	}
	if tools != nil {
		if k, ok := program(r); ok {
			tools.Program = k.Name
		}
		s.d.Agent.Run(r.Context(), w, tools, agent.Engine{Base: strings.TrimSuffix(base, "/"), Key: s.d.Engine.UpstreamKey()}, caller(r))
		return
	}
	rp := &httputil.ReverseProxy{
		Rewrite: func(pr *httputil.ProxyRequest) {
			pr.SetURL(target)
			pr.Out.Body = io.NopCloser(bytes.NewReader(body))
			pr.Out.ContentLength = int64(len(body))
			// The upstream never sees the daemon token or an application
			// key; it gets its own key.
			pr.Out.Header.Del("Authorization")
			pr.Out.Header.Del("X-Api-Key")
			if k := s.d.Engine.UpstreamKey(); k != "" {
				pr.Out.Header.Set("Authorization", "Bearer "+k)
			}
		},
		FlushInterval: -1, // stream SSE tokens as they arrive
		ErrorHandler: func(w http.ResponseWriter, _ *http.Request, err error) {
			writeErr(w, http.StatusBadGateway, "llama-server: "+err.Error())
		},
	}
	rp.ServeHTTP(w, r)
}

// hasModel: this computer has the model, as far as its list says.
func (s *Server) hasModel(name string) bool {
	if name == s.d.Engine.Current() {
		return true
	}
	all, err := s.d.Engine.Models()
	return err != nil || slices.ContainsFunc(all, func(m engine.Model) bool { return strings.EqualFold(m.Name, name) })
}

func (s *Server) shutdown(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusAccepted, map[string]string{"status": "shutting down"})
	if f, ok := w.(http.Flusher); ok {
		f.Flush()
	}
	if s.d.Shutdown != nil {
		go func() { time.Sleep(50 * time.Millisecond); s.d.Shutdown() }()
	}
}

func (s *Server) wgStatus(w http.ResponseWriter, _ *http.Request) {
	if s.d.WireGuard == nil {
		writeErr(w, http.StatusNotImplemented, "WireGuard is not managed by the daemon on this OS")
		return
	}
	st, err := s.d.WireGuard.Status()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, st)
}

func (s *Server) wgInstall(w http.ResponseWriter, r *http.Request) {
	if s.d.WireGuard == nil {
		writeErr(w, http.StatusNotImplemented, "WireGuard is not managed by the daemon on this OS")
		return
	}
	var cfg wgconf.Config
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<14))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&cfg); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return
	}
	if err := cfg.Validate(); err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if err := s.d.WireGuard.Install(cfg); err != nil {
		writeWireGuardErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"success": true})
}

func (s *Server) wgAction(w http.ResponseWriter, r *http.Request) {
	if s.d.WireGuard == nil {
		writeErr(w, http.StatusNotImplemented, "WireGuard is not managed by the daemon on this OS")
		return
	}
	var err error
	switch r.PathValue("action") {
	case "start":
		err = s.d.WireGuard.Start()
	case "stop":
		err = s.d.WireGuard.Stop()
	case "uninstall":
		err = s.d.WireGuard.Uninstall()
	default:
		writeErr(w, http.StatusNotFound, "no such endpoint")
		return
	}
	if err != nil {
		writeWireGuardErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"success": true})
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

// namedModels is how many models an error names; GET /v1/models has them all.
const namedModels = 10

// noSuchModel answers as OpenAI and the Coordinator do for a name that isn't
// known here, so that a program can tell it from a wrong address. It says what
// to ask for in its place.
func (s *Server) noSuchModel(w http.ResponseWriter, model string) {
	there := "There is no model yet: download one first"
	if ms, err := s.d.Engine.Models(); err != nil {
		there = "GET /v1/models lists what there is"
	} else if len(ms) > 0 {
		names := make([]string, 0, namedModels+1)
		for _, m := range ms[:min(len(ms), namedModels)] {
			names = append(names, m.Name)
		}
		if len(ms) > namedModels {
			names = append(names, "...")
		}
		there = "Ask for one of: " + strings.Join(names, ", ")
	}
	writeJSON(w, http.StatusNotFound, map[string]any{"error": map[string]any{
		"message": "model not found: " + model + ". " + there,
		"type":    "invalid_request_error", "code": "model_not_found", "param": "model",
	}})
}

// writeNotAllowed: the organisation's rule refuses the model. The code is the
// one that the Coordinator's API uses.
func writeNotAllowed(w http.ResponseWriter, why string) {
	writeJSON(w, http.StatusForbidden, map[string]any{"error": map[string]any{
		"message": why, "type": "invalid_request_error", "code": "model_not_allowed",
	}})
}

func writeErr(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]any{"error": map[string]any{"message": msg, "code": code}})
}
