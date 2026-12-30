// =============================================================================
// FILE: nettrades-node/internal/api/agent.go
// PURPOSE:
//
//	The routes of the assistant's tools (#645, ADR-050), for the Launcher:
//
//	  GET /v1/agent         {"available", "why", "folders", "tools", "limits"}
//	  PUT /v1/agent         {"folders": ["/home/me/reports"]}: these and no
//	                        others; an empty list turns the tools off
//	  GET /v1/agent/calls   the last calls, the newest first
//
//	A run itself is a request to POST /v1/responses (internal/agent). The same
//	rules hold for the Launcher and for a program. A program needs the scope
//	"agents" on its key too, because the tools show it the person's files.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"slices"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/agent"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
)

// keyOf is where guard puts the application key of a request.
type keyOf struct{}

// program is the key of a program; false: the request is the Launcher's.
func program(r *http.Request) (appkeys.Key, bool) {
	k, ok := r.Context().Value(keyOf{}).(appkeys.Key)
	return k, ok
}

// caller is who asks, as the record has it.
func caller(r *http.Request) string {
	if k, ok := program(r); ok {
		return k.ID
	}
	return "launcher"
}

const noAgent = "the assistant's tools can't be used: the NODE's database isn't available"

// mayUseTools answers the request itself when it may not use the tools.
func (s *Server) mayUseTools(w http.ResponseWriter, r *http.Request) bool {
	if k, ok := program(r); ok && !slices.Contains(k.Scopes, appkeys.ScopeAgents) {
		writeErr(w, http.StatusForbidden, "this application key doesn't allow the NODE's own tools")
		return false
	}
	if s.d.Agent == nil {
		writeErr(w, http.StatusServiceUnavailable, noAgent)
		return false
	}
	if err := s.d.Agent.Allowed(); err != nil {
		writeErr(w, http.StatusForbidden, err.Error())
		return false
	}
	folders, err := s.d.Agent.Record.Folders(r.Context())
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return false
	}
	if len(folders) == 0 {
		writeErr(w, http.StatusConflict, "the assistant's tools are off: no folder is chosen")
		return false
	}
	return true
}

// canUseTools: false when the model's file says that it wasn't made for them.
func (s *Server) canUseTools(model string) bool {
	all, err := s.d.Engine.Models()
	if err != nil {
		return true // the engine will say
	}
	for _, m := range all {
		if m.Name == model {
			return m.ToolCalls
		}
	}
	return true
}

func (s *Server) agentState(w http.ResponseWriter, r *http.Request) {
	if s.d.Agent == nil {
		writeErr(w, http.StatusServiceUnavailable, noAgent)
		return
	}
	folders, err := s.d.Agent.Record.Folders(r.Context())
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	why := ""
	if err := s.d.Agent.Allowed(); err != nil {
		why = err.Error()
	}
	type tool struct {
		Name        string `json:"name"`
		Description string `json:"description"`
	}
	tools := []tool{}
	for _, t := range agent.Tools {
		tools = append(tools, tool{t.Name, t.Description})
	}
	l := agent.DefaultLimits
	writeJSON(w, http.StatusOK, map[string]any{
		"available": why == "", "why": why, "folders": folders, "tools": tools,
		"limits": map[string]int{"tool_calls": l.Calls, "output_tokens": l.Tokens, "seconds": l.Seconds},
	})
}

func (s *Server) agentFolders(w http.ResponseWriter, r *http.Request) {
	if s.d.Agent == nil {
		writeErr(w, http.StatusServiceUnavailable, noAgent)
		return
	}
	var body struct {
		Folders []string `json:"folders"`
	}
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<18))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&body); err != nil || body.Folders == nil {
		writeErr(w, http.StatusBadRequest, `the body is {"folders": [...]}`)
		return
	}
	// Taking folders away is always possible.
	if err := s.d.Agent.Allowed(); err != nil && len(body.Folders) > 0 {
		writeErr(w, http.StatusForbidden, err.Error())
		return
	}
	switch err := s.d.Agent.Record.Choose(r.Context(), body.Folders); {
	case errors.Is(err, agent.ErrFolder):
		writeErr(w, http.StatusBadRequest, err.Error())
	case err != nil:
		writeErr(w, http.StatusInternalServerError, err.Error())
	default:
		s.agentState(w, r)
	}
}

func (s *Server) agentCalls(w http.ResponseWriter, r *http.Request) {
	if s.d.Agent == nil {
		writeErr(w, http.StatusServiceUnavailable, noAgent)
		return
	}
	calls, err := s.d.Agent.Record.Calls(r.Context())
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"calls": calls})
}
