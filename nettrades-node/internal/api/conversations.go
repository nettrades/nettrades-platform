// =============================================================================
// FILE: nettrades-node/internal/api/conversations.go
// PURPOSE:
//
//	The routes of the saved conversations (internal/history, #9). They need
//	the Launcher's token: an application key gets 403, so no application can
//	read what a person wrote.
//
//	PUT /v1/conversations/{id} sends the messages from a place on:
//	  {"title": "...", "from": 0, "messages": [{"role": "user", "content": "..."}]}
//	"instructions": {"name", "text"} are what the model is told in this
//	conversation (#296); with both empty it has none any more, and left out
//	they stay as they are.
//	The id is a UUID that the caller makes. Sending the same again changes
//	nothing, so a caller that got no answer can repeat it.
//
//	DELETE /v1/conversations/{id} answers 204 when it is removed for good, 200
//	{"kept": true} when it left the list and the organisation's rule keeps it for
//	a time, and 403 when the organisation doesn't allow it (#644).
//	DELETE /v1/conversations says how many of each.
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
	"strconv"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/preset"
)

const maxConversationBody = 16 << 20

// Conversations is what the API needs from internal/history.
type Conversations interface {
	SaveWith(ctx context.Context, id, title string, from int, messages []history.Message, told *preset.Instructions) (history.Conversation, error)
	List(ctx context.Context, before *history.Conversation, limit int) ([]history.Conversation, error)
	Get(ctx context.Context, id string) (history.Conversation, []history.Message, error)
	Delete(ctx context.Context, id string) (kept bool, err error)
	DeleteAll(ctx context.Context) (history.Deleted, error)
}

// conversations gives the store, or answers that there is none.
func (s *Server) conversations(w http.ResponseWriter) (Conversations, bool) {
	if s.d.Conversations == nil {
		writeErr(w, http.StatusServiceUnavailable, "conversations can't be saved on this computer now: the log of the NODE says why")
		return nil, false
	}
	return s.d.Conversations, true
}

func conversationErr(w http.ResponseWriter, err error) {
	var invalid history.InvalidError
	code := http.StatusInternalServerError
	switch {
	case errors.As(err, &invalid), errors.Is(err, preset.ErrInvalid):
		code = http.StatusUnprocessableEntity
	case errors.Is(err, history.ErrNotFound):
		code = http.StatusNotFound
	case errors.Is(err, history.ErrPlace):
		code = http.StatusConflict
	case errors.Is(err, history.ErrKept):
		code = http.StatusForbidden
	case errors.Is(err, history.ErrLocked):
		code = http.StatusServiceUnavailable
	}
	writeErr(w, code, err.Error())
}

// listConversations: ?limit= and, for the next page, ?before=<changed_at>&id=<id>
// of the last one.
func (s *Server) listConversations(w http.ResponseWriter, r *http.Request) {
	c, ok := s.conversations(w)
	if !ok {
		return
	}
	q := r.URL.Query()
	var before *history.Conversation
	if v := q.Get("before"); v != "" {
		at, err := time.Parse(time.RFC3339Nano, v)
		if err != nil {
			writeErr(w, http.StatusUnprocessableEntity, "before is the changed_at of a conversation")
			return
		}
		before = &history.Conversation{ID: q.Get("id"), ChangedAt: at}
	}
	limit := 0
	if v := q.Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 || n > history.MaxPage {
			writeErr(w, http.StatusUnprocessableEntity, "limit is a number from 1 to "+strconv.Itoa(history.MaxPage))
			return
		}
		limit = n
	}
	list, err := c.List(r.Context(), before, limit)
	if err != nil {
		conversationErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"conversations": list})
}

func (s *Server) getConversation(w http.ResponseWriter, r *http.Request) {
	c, ok := s.conversations(w)
	if !ok {
		return
	}
	found, messages, err := c.Get(r.Context(), r.PathValue("id"))
	if err != nil {
		conversationErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"conversation": found, "messages": messages})
}

func (s *Server) saveConversation(w http.ResponseWriter, r *http.Request) {
	c, ok := s.conversations(w)
	if !ok {
		return
	}
	var body struct {
		Title        string               `json:"title"`
		From         int                  `json:"from"`
		Messages     []history.Message    `json:"messages"`
		Instructions *preset.Instructions `json:"instructions"`
	}
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxConversationBody))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&body); err != nil {
		var large *http.MaxBytesError
		if errors.As(err, &large) {
			writeErr(w, http.StatusRequestEntityTooLarge, "the conversation is too large to be saved")
			return
		}
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return
	}
	saved, err := c.SaveWith(r.Context(), r.PathValue("id"), body.Title, body.From, body.Messages, body.Instructions)
	if err != nil {
		conversationErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"conversation": saved})
}

func (s *Server) deleteConversation(w http.ResponseWriter, r *http.Request) {
	c, ok := s.conversations(w)
	if !ok {
		return
	}
	kept, err := c.Delete(r.Context(), r.PathValue("id"))
	if err != nil {
		conversationErr(w, err)
		return
	}
	if kept {
		writeJSON(w, http.StatusOK, map[string]bool{"kept": true})
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) deleteConversations(w http.ResponseWriter, r *http.Request) {
	c, ok := s.conversations(w)
	if !ok {
		return
	}
	deleted, err := c.DeleteAll(r.Context())
	if err != nil {
		conversationErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, deleted)
}
