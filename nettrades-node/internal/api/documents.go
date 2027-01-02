// =============================================================================
// FILE: nettrades-node/internal/api/documents.go
// PURPOSE:
//
//	The routes of the documents that the person adds for the assistant
//	(#647), for the Launcher:
//
//	  GET    /v1/documents                        {"documents", "available",
//	                                              "why", "kinds", "limits"}
//	  POST   /v1/documents?name=lease.docx        the file is the body
//	  POST   /v1/documents/read?name=lease.docx   {"parts": [{"page", "heading",
//	                                              "text"}]}: what is in a file that
//	                                              goes with one question (#296).
//	                                              Nothing of it is kept
//	  DELETE /v1/documents/{id}                   for good
//	  GET    /v1/documents/{id}/passages/{number} what a source leads to
//	  POST   /v1/documents/search                 {"query", "limit"}
//	  POST   /v1/documents/meaning                {"site"}: gets the model that
//	                                              finds them by meaning too
//	  DELETE /v1/documents/meaning                removes it
//
//	An application key can use none of them (keyScopes in api.go). A program
//	with the scope for agents gets what a model finds, as with the files.
//	Seeing the list and removing always work, also when an organisation
//	doesn't allow the documents.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strconv"
	"strings"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/documents"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/embedder"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
)

// documents answers the request itself when there can be none. using: it adds
// or reads, which needs to be allowed.
func (s *Server) documents(w http.ResponseWriter, using bool) *documents.Store {
	if s.d.Agent == nil || s.d.Agent.Documents == nil {
		writeErr(w, http.StatusServiceUnavailable, "the documents can't be used: the NODE's database isn't available")
		return nil
	}
	if using {
		if err := s.d.Agent.CanSearch(); err != nil {
			writeErr(w, http.StatusForbidden, err.Error())
			return nil
		}
	}
	return s.d.Agent.Documents
}

func writeDocumentErr(w http.ResponseWriter, err error) {
	code := http.StatusInternalServerError
	switch {
	case errors.Is(err, documents.ErrNotFound):
		code = http.StatusNotFound
	case errors.Is(err, documents.ErrUnreadable):
		code = http.StatusUnprocessableEntity
	case errors.Is(err, documents.ErrFull):
		code = http.StatusConflict
	case errors.Is(err, history.ErrLocked):
		writeErr(w, http.StatusServiceUnavailable, "the documents can't be decrypted now: this computer's keychain doesn't answer. Unlock it or sign in again")
		return
	}
	writeErr(w, code, err.Error())
}

func (s *Server) listDocuments(w http.ResponseWriter, r *http.Request) {
	all := s.documents(w, false)
	if all == nil {
		return
	}
	list, err := all.List(r.Context())
	if err != nil {
		writeDocumentErr(w, err)
		return
	}
	why := ""
	if err := s.d.Agent.CanSearch(); err != nil {
		why = err.Error()
	}
	var meaning any // null: this NODE can't
	if s.d.Meaning != nil {
		waiting, err := all.Waiting(r.Context())
		if err != nil {
			writeDocumentErr(w, err)
			return
		}
		meaning = struct {
			embedder.Status
			Waiting int `json:"waiting_passages"`
		}{s.d.Meaning.Status(), waiting}
	}
	writeJSON(w, http.StatusOK, map[string]any{"meaning": meaning, "documents": list, "available": why == "", "why": why, "kinds": documents.Kinds,
		"limits": map[string]int{"documents": documents.MaxDocuments, "passages": documents.MaxPassages, "file_bytes": documents.MaxFile}})
}

// documentFile is the body of the request, or answers why there is none.
func documentFile(w http.ResponseWriter, r *http.Request) ([]byte, bool) {
	file, err := io.ReadAll(http.MaxBytesReader(w, r.Body, documents.MaxFile))
	if err == nil {
		return file, true
	}
	var large *http.MaxBytesError
	if errors.As(err, &large) {
		writeErr(w, http.StatusRequestEntityTooLarge, fmt.Sprintf("a document can have %d MB at most", documents.MaxFile>>20))
	} else {
		writeErr(w, http.StatusBadRequest, "the file didn't arrive completely")
	}
	return nil, false
}

func (s *Server) readDocument(w http.ResponseWriter, r *http.Request) {
	all := s.documents(w, true)
	if all == nil {
		return
	}
	file, ok := documentFile(w, r)
	if !ok {
		return
	}
	parts, err := all.Parts(r.Context(), r.URL.Query().Get("name"), file)
	if err != nil {
		writeDocumentErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"parts": parts})
}

func (s *Server) addDocument(w http.ResponseWriter, r *http.Request) {
	all := s.documents(w, true)
	if all == nil {
		return
	}
	file, ok := documentFile(w, r)
	if !ok {
		return
	}
	d, err := all.Add(r.Context(), r.URL.Query().Get("name"), file)
	if err != nil {
		writeDocumentErr(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, d)
}

func (s *Server) removeDocument(w http.ResponseWriter, r *http.Request) {
	all := s.documents(w, false)
	if all == nil {
		return
	}
	if err := all.Remove(r.Context(), r.PathValue("id")); err != nil {
		writeDocumentErr(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) documentPassage(w http.ResponseWriter, r *http.Request) {
	all := s.documents(w, true)
	if all == nil {
		return
	}
	number, _ := strconv.Atoi(r.PathValue("number")) // 0: there is none
	p, err := all.Passage(r.Context(), r.PathValue("id"), number)
	if err != nil {
		writeDocumentErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *Server) searchDocuments(w http.ResponseWriter, r *http.Request) {
	all := s.documents(w, true)
	if all == nil {
		return
	}
	b := struct {
		Query string `json:"query"`
		Limit int    `json:"limit"`
	}{Limit: 5}
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<16))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&b); err != nil || strings.TrimSpace(b.Query) == "" || b.Limit < 1 || b.Limit > documents.MaxFound {
		writeErr(w, http.StatusBadRequest, fmt.Sprintf(`the body is {"query": "..."}, and "limit" from 1 to %d if you like`, documents.MaxFound))
		return
	}
	found, meaning, err := all.Search(r.Context(), b.Query, b.Limit)
	if err != nil {
		writeDocumentErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"passages": found, "by_meaning": meaning})
}

const noMeaning = "this NODE can't find documents by meaning"

// getMeaning downloads the model. Its passages follow by themselves.
func (s *Server) getMeaning(w http.ResponseWriter, r *http.Request) {
	all := s.documents(w, true)
	if all == nil {
		return
	}
	if s.d.Meaning == nil {
		writeErr(w, http.StatusNotImplemented, noMeaning)
		return
	}
	var b struct {
		Site string `json:"site"`
	}
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<12))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&b); err != nil {
		writeErr(w, http.StatusBadRequest, embedder.ErrSite.Error())
		return
	}
	switch err := s.d.Meaning.Get(s.d.BaseCtx, b.Site); {
	case errors.Is(err, embedder.ErrSite):
		writeErr(w, http.StatusBadRequest, err.Error())
	case err != nil:
		writeErr(w, http.StatusInternalServerError, err.Error())
	default:
		s.listDocuments(w, r)
	}
}

// removeMeaning deletes the model and what it made of the documents.
func (s *Server) removeMeaning(w http.ResponseWriter, r *http.Request) {
	all := s.documents(w, false)
	if all == nil {
		return
	}
	if s.d.Meaning == nil {
		writeErr(w, http.StatusNotImplemented, noMeaning)
		return
	}
	err := s.d.Meaning.Remove(r.Context())
	if err == nil {
		err = all.Forget(r.Context())
	}
	if err != nil {
		writeDocumentErr(w, err)
		return
	}
	s.listDocuments(w, r)
}
