// =============================================================================
// FILE: nettrades-node/internal/api/presets.go
// PURPOSE:
//
//	The routes of saved instructions (internal/preset, #296). Only the
//	Launcher's own token gets here, never an application key: they are the
//	person's own words.
//
//	  GET    /v1/presets       {"presets": [{"id", "name", "text", "changed_at"}]}
//	  PUT    /v1/presets/{id}  {"name", "text"}; the id is a UUID that the
//	                           caller makes, so it can repeat a request
//	  DELETE /v1/presets/{id}  204
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/preset"
)

// As JSON a character can take six bytes, and beyond 16 bits twelve.
const maxPresetBody = 12*(preset.MaxText+preset.MaxName) + 1<<10

// Presets is what the API needs from internal/preset.
type Presets interface {
	List(ctx context.Context) ([]preset.Preset, error)
	Put(ctx context.Context, id string, i preset.Instructions) (preset.Preset, error)
	Delete(ctx context.Context, id string) error
}

func (s *Server) presets(w http.ResponseWriter) (Presets, bool) {
	if s.d.Presets == nil {
		writeErr(w, http.StatusServiceUnavailable, "instructions can't be saved on this computer now: the log of the NODE says why")
		return nil, false
	}
	return s.d.Presets, true
}

func presetErr(w http.ResponseWriter, err error) {
	code := http.StatusInternalServerError
	switch {
	case errors.Is(err, preset.ErrInvalid):
		code = http.StatusUnprocessableEntity
	case errors.Is(err, preset.ErrNotFound):
		code = http.StatusNotFound
	case errors.Is(err, history.ErrLocked):
		code = http.StatusServiceUnavailable
	}
	writeErr(w, code, err.Error())
}

func (s *Server) listPresets(w http.ResponseWriter, r *http.Request) {
	p, ok := s.presets(w)
	if !ok {
		return
	}
	all, err := p.List(r.Context())
	if err != nil {
		presetErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"presets": all})
}

func (s *Server) putPreset(w http.ResponseWriter, r *http.Request) {
	p, ok := s.presets(w)
	if !ok {
		return
	}
	var body preset.Instructions
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxPresetBody))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&body); err != nil {
		var large *http.MaxBytesError
		if errors.As(err, &large) {
			writeErr(w, http.StatusRequestEntityTooLarge, "these instructions are too long")
			return
		}
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return
	}
	saved, err := p.Put(r.Context(), r.PathValue("id"), body)
	if err != nil {
		presetErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"preset": saved})
}

func (s *Server) deletePreset(w http.ResponseWriter, r *http.Request) {
	p, ok := s.presets(w)
	if !ok {
		return
	}
	if err := p.Delete(r.Context(), r.PathValue("id")); err != nil {
		presetErr(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
