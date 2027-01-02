// =============================================================================
// FILE: nettrades-node/internal/coordlink/work.go
// PURPOSE:
//
//	The questions of other people in the organisation that this NODE answers
//	(#611, ADR-024). The protocol is at the top of src/core/node_work.py:
//
//	  Next    POST /nodes/work         waits until there is a question
//	  Answer  POST /nodes/work/answer  the answer, while it is written
//
//	The NODE calls the Coordinator, never the other way round, on the same
//	pinned connection as its heartbeats. One connection carries both requests,
//	so the answer reaches the replica of the Coordinator that has the question.
//	A NODE that answers several at once has one Work for each (#944).
//
//	What to do with a question is internal/answering's.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package coordlink

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strconv"
	"time"
)

// offerTakes is longer than the Coordinator keeps an offer open.
const offerTakes = 45 * time.Second

// questionMax is the longest question that is read: the Coordinator takes
// none that is longer than 32 MB.
const questionMax = 40 << 20

var (
	// ErrNotAsked: an administrator hasn't let this computer answer.
	ErrNotAsked = errors.New("this computer isn't one of those that answer for other people")
	// ErrNotOurs: the Coordinator doesn't have the model that is loaded.
	ErrNotOurs = errors.New("the model that is loaded isn't one of the Coordinator's")
	// ErrNobodyWaits: whoever asked has gone, or got an answer elsewhere.
	ErrNobodyWaits = errors.New("nobody waits for this answer any more")
)

// Question is one that this NODE got.
type Question struct {
	Job     string          `json:"job"`
	Request json.RawMessage `json:"request"` // an OpenAI chat request
}

// Work asks for questions and sends the answers.
type Work struct {
	enrolment Enrolment
	key       ed25519.PrivateKey
	client    *http.Client
}

// NewWork uses the enrolment's own connection, and only one.
func NewWork(e Enrolment, key ed25519.PrivateKey) (*Work, error) {
	client, err := ClientFor(e, 0)
	if err != nil {
		return nil, err
	}
	if t, ok := client.Transport.(*http.Transport); ok {
		t.MaxConnsPerHost = 1
	}
	return &Work{enrolment: e, key: key, client: client}, nil
}

// Next waits for a question for the model with this SHA-256. nil: none came
// in the time that the Coordinator waits, and the NODE asks again. busy is how
// many answers this NODE writes now: the Coordinator asks the one with the fewest
// first. An older Coordinator takes no notice of it.
func (w *Work) Next(parent context.Context, sha256 string, busy int) (*Question, error) {
	ctx, cancel := context.WithTimeout(parent, offerTakes)
	defer cancel()
	body, _ := json.Marshal(map[string]string{"sha256": sha256})
	token, err := w.enrolment.sign(w.key, body)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, w.enrolment.CoordinatorURL+"/nodes/work", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	if busy > 0 {
		req.Header.Set("X-NETTRADES-Busy", strconv.Itoa(busy))
	}
	resp, err := w.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	// Read to its end, so that the connection can carry the answer.
	raw, err := io.ReadAll(io.LimitReader(resp.Body, questionMax))
	switch {
	case err != nil:
		return nil, err
	case resp.StatusCode == http.StatusNoContent:
		return nil, nil
	case resp.StatusCode == http.StatusForbidden:
		return nil, ErrNotAsked
	case resp.StatusCode == http.StatusConflict:
		return nil, ErrNotOurs
	case resp.StatusCode != http.StatusOK:
		return nil, fmt.Errorf("the Coordinator gave no question: HTTP %d", resp.StatusCode)
	}
	var q Question
	if err := json.Unmarshal(raw, &q); err != nil || q.Job == "" || len(q.Request) == 0 {
		return nil, errors.New("the Coordinator's question can't be read")
	}
	return &q, nil
}

// Answer sends what frames gives until its end. It returns early when nobody
// waits any more.
func (w *Work) Answer(ctx context.Context, job string, frames io.Reader) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, w.enrolment.CoordinatorURL+"/nodes/work/answer", frames)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/octet-stream")
	req.Header.Set("X-NETTRADES-Job", job)
	resp, err := w.client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, answerMax))
	switch resp.StatusCode {
	case http.StatusNoContent:
		return nil
	case http.StatusGone:
		return ErrNobodyWaits
	}
	return fmt.Errorf("the Coordinator didn't take the answer: HTTP %d", resp.StatusCode)
}
