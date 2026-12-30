// =============================================================================
// FILE: nettrades-node/internal/api/agent_servers.go
// PURPOSE:
//
//	The routes of the programs with tools that the person adds for the
//	assistant (#646), for the Launcher:
//
//	  GET    /v1/agent/servers                 {"servers": [...]}
//	  PUT    /v1/agent/servers/{name}          {"command", "args", "settings"}:
//	                                           add or replace; not approved then
//	  DELETE /v1/agent/servers/{name}
//	  POST   /v1/agent/servers/{name}/check    start it, and see its tools
//	  POST   /v1/agent/servers/{name}/approve  {"digest"}: what the person saw
//	  PUT    /v1/agent/servers/{name}/use      {"on", "tools": {"search": "ask"}}
//
//	Each gives the server as it is then. No route gives the value of a
//	setting. An application key can use none of them (keyScopes in api.go).
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/agent"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
)

// serverNames are the programs that a request can ask for.
func (s *Server) serverNames(r *http.Request) []string {
	if s.d.Agent == nil || s.d.Agent.Servers == nil {
		return nil
	}
	names, _ := s.d.Agent.Servers.Names(r.Context()) // without them the label isn't known
	return names
}

// servers answers the request itself when there can be none.
func (s *Server) servers(w http.ResponseWriter) *agent.Servers {
	if s.d.Agent == nil || s.d.Agent.Servers == nil {
		writeErr(w, http.StatusServiceUnavailable, noAgent)
		return nil
	}
	return s.d.Agent.Servers
}

func (s *Server) agentServers(w http.ResponseWriter, r *http.Request) {
	all := s.servers(w)
	if all == nil {
		return
	}
	list, err := all.List(r.Context())
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"servers": list})
}

// withServer reads a body, does something, and gives the server as it is then.
func (s *Server) withServer(w http.ResponseWriter, r *http.Request, body any, does func(all *agent.Servers, name string) error) {
	all := s.servers(w)
	if all == nil {
		return
	}
	if body != nil {
		dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20))
		dec.DisallowUnknownFields()
		if err := dec.Decode(body); err != nil {
			writeErr(w, http.StatusBadRequest, "the body can't be read: "+err.Error())
			return
		}
	}
	name := r.PathValue("name")
	err := does(all, name)
	if err == nil {
		var now agent.Server
		if now, err = all.Get(r.Context(), name); err == nil {
			writeJSON(w, http.StatusOK, now)
			return
		}
	}
	switch {
	case errors.Is(err, agent.ErrNoServer):
		writeErr(w, http.StatusNotFound, err.Error())
	case errors.Is(err, agent.ErrServer):
		writeErr(w, http.StatusBadRequest, err.Error())
	case errors.Is(err, agent.ErrShown):
		writeErr(w, http.StatusConflict, err.Error())
	case errors.Is(err, history.ErrLocked):
		writeErr(w, http.StatusServiceUnavailable, "the settings can't be encrypted now: this computer's keychain doesn't answer. Unlock it or sign in again")
	default:
		writeErr(w, http.StatusInternalServerError, err.Error())
	}
}

func (s *Server) putAgentServer(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Command  string             `json:"command"`
		Args     []string           `json:"args"`
		Settings map[string]*string `json:"settings"`
	}
	s.withServer(w, r, &b, func(all *agent.Servers, name string) error {
		return all.Put(r.Context(), name, b.Command, b.Args, b.Settings)
	})
}

func (s *Server) removeAgentServer(w http.ResponseWriter, r *http.Request) {
	all := s.servers(w)
	if all == nil {
		return
	}
	switch err := all.Remove(r.Context(), r.PathValue("name")); {
	case errors.Is(err, agent.ErrNoServer):
		writeErr(w, http.StatusNotFound, err.Error())
	case err != nil:
		writeErr(w, http.StatusInternalServerError, err.Error())
	default:
		w.WriteHeader(http.StatusNoContent)
	}
}

func (s *Server) checkAgentServer(w http.ResponseWriter, r *http.Request) {
	s.withServer(w, r, nil, func(all *agent.Servers, name string) error { return all.Check(r.Context(), name) })
}

func (s *Server) approveAgentServer(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Digest string `json:"digest"`
	}
	s.withServer(w, r, &b, func(all *agent.Servers, name string) error { return all.Approve(r.Context(), name, b.Digest) })
}

func (s *Server) useAgentServer(w http.ResponseWriter, r *http.Request) {
	var b struct {
		On    *bool             `json:"on"`
		Tools map[string]string `json:"tools"`
	}
	s.withServer(w, r, &b, func(all *agent.Servers, name string) error {
		if len(b.Tools) > 0 {
			if err := all.Use(r.Context(), name, b.Tools); err != nil {
				return err
			}
		}
		if b.On != nil {
			return all.Switch(r.Context(), name, *b.On)
		}
		return nil
	})
}
