// =============================================================================
// FILE: nettrades-node/internal/api/model_settings.go
// PURPOSE:
//
//	What a person chose for one model (#296, internal/modelset): its context
//	length, whether it uses the graphics card, and its temperature.
//
//	  GET /v1/model-settings/{name}  {"model", "settings", "context", "loaded"}
//	      context: the shortest and the longest context to choose
//	      loaded:  the model runs now, so a change starts it again
//	  PUT /v1/model-settings/{name}  all three choices; null or "" is "as the
//	      program decides". Nothing is stopped: the model starts again with
//	      them at the next question.
//
//	Only the Launcher's own token gets here, never an application key: the
//	choices count for everybody who uses this model.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package api

import (
	"context"
	"encoding/json"
	"errors"
	"log"
	"net/http"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/modelset"
)

// ModelSettings is what the API needs from internal/modelset.
type ModelSettings interface {
	Get(ctx context.Context, model string) (modelset.Settings, error)
	Put(ctx context.Context, model string, v modelset.Settings) error
	Forget(ctx context.Context, model string) error
}

// modelOfSettings is the model that a request names. false: it has answered.
func (s *Server) modelOfSettings(w http.ResponseWriter, r *http.Request) (m engine.Model, ok bool) {
	if s.d.ModelSettings == nil {
		writeErr(w, http.StatusNotImplemented, "models have no settings on this NODE")
		return m, false
	}
	all, err := s.d.Engine.Models()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return m, false
	}
	for _, m := range all {
		if m.Name == r.PathValue("name") {
			return m, true
		}
	}
	writeErr(w, http.StatusNotFound, "no such model")
	return m, false
}

func (s *Server) writeModelSettings(w http.ResponseWriter, m engine.Model, set modelset.Settings) {
	writeJSON(w, http.StatusOK, map[string]any{
		"model": m.Name, "settings": set, "context": modelset.ContextLimits(m.ContextLength), "loaded": s.d.Engine.Current() == m.Name,
	})
}

func (s *Server) getModelSettings(w http.ResponseWriter, r *http.Request) {
	m, ok := s.modelOfSettings(w, r)
	if !ok {
		return
	}
	set, err := s.d.ModelSettings.Get(r.Context(), m.Name)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err.Error())
		return
	}
	s.writeModelSettings(w, m, set)
}

func (s *Server) putModelSettings(w http.ResponseWriter, r *http.Request) {
	m, ok := s.modelOfSettings(w, r)
	if !ok {
		return
	}
	var set modelset.Settings
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4<<10))
	// A misspelled name would otherwise silently reset what it means.
	dec.DisallowUnknownFields()
	if err := dec.Decode(&set); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body: "+err.Error())
		return
	}
	if dec.More() {
		writeErr(w, http.StatusBadRequest, "invalid JSON body: one JSON object expected")
		return
	}
	if err := set.Check(modelset.ContextLimits(m.ContextLength)); err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	switch err := s.d.ModelSettings.Put(r.Context(), m.Name, set); {
	case errors.Is(err, modelset.ErrNoStore):
		writeErr(w, http.StatusServiceUnavailable, err.Error())
	case err != nil:
		writeErr(w, http.StatusInternalServerError, "the settings weren't saved: "+err.Error())
	default:
		s.writeModelSettings(w, m, set)
	}
}

// contextInForce is the context a model answers with: the one chosen, or its
// own. Editors read it from the list of models to know how much they can send.
func (s *Server) contextInForce(ctx context.Context, m engine.Model) uint64 {
	if s.d.ModelSettings != nil {
		if set, err := s.d.ModelSettings.Get(ctx, m.Name); err == nil && set.ContextLength != nil {
			return uint64(*set.ContextLength)
		}
	}
	return m.ContextLength
}

// forgetModelSettings removes them with a model that was deleted. The model
// is gone by then, so a failure isn't one of the request.
func (s *Server) forgetModelSettings(ctx context.Context, name string) {
	if s.d.ModelSettings == nil {
		return
	}
	if err := s.d.ModelSettings.Forget(ctx, name); err != nil {
		log.Printf("the settings of the deleted model %s are still there: %v", name, err)
	}
}
