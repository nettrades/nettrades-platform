// =============================================================================
// FILE: nettrades-node/internal/answering/room.go
// PURPOSE:
//
//	How many questions of others are answered at the same time (#944), and
//	whether there is room for one more.
//
//	WHY ROOM COUNTS. All answers share one context in the engine. When it is
//	full, llama-server ends EVERY answer that is being written, not only the one
//	that was too long. Measured with b13047, context 2,048: two conversations of
//	900 words at once, and both people got "Context size has been exceeded".
//	So one more begins only when it fits beside the others.
//
//	WHAT ONE NEEDS. Its question, and what the answer may become:
//	  - the question: three bytes of text for one token. Ordinary text has more
//	    bytes in a token, so this is rather too much than too little. A picture
//	    counts pictureTokens, not the length of its data;
//	  - the answer: the limit that the question names. Without one, a quarter of
//	    the context, answerLeast at least. An answer that gets longer counts with
//	    what it has become.
//	One question alone always has room: the engine itself says when it is too
//	long.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package answering

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

const (
	// Most is how many questions are answered at the same time at most, also
	// when the engine has more places.
	Most = 4

	bytesPerToken = 3
	pictureTokens = 1500
	answerLeast   = 4096
	// roomWait is how long a question that this computer has waits for room.
	// Then another computer is asked.
	roomWait = 20 * time.Second
)

// Size is what the engine that runs now can hold.
type Size struct {
	Places  int // answers beside each other
	Context int // tokens, for all of them together
}

// one is a question that is being answered.
type one struct {
	question int // tokens
	answer   int // tokens that it may become
	written  atomic.Int64
}

func (o *one) needs() int { return o.question + max(o.answer, int(o.written.Load())) }

// needed reads what a question will need in a context of this size.
func needed(question []byte, contextTokens int) *one {
	var q struct {
		Messages   json.RawMessage `json:"messages"`
		Tools      json.RawMessage `json:"tools"`
		MaxTokens  int             `json:"max_tokens"`
		MaxTokens2 int             `json:"max_completion_tokens"`
	}
	_ = json.Unmarshal(question, &q) // what can't be read needs the least
	var messages any
	_ = json.Unmarshal(q.Messages, &messages)
	n := &one{question: tokens(messages) + len(q.Tools)/bytesPerToken, answer: max(contextTokens/4, answerLeast)}
	if limit := max(q.MaxTokens, q.MaxTokens2); limit > 0 {
		n.answer = limit
	}
	return n
}

// tokens counts the text and the pictures of messages, however deep they are.
func tokens(v any) int {
	switch v := v.(type) {
	case string:
		if strings.HasPrefix(v, "data:") {
			return pictureTokens
		}
		return len(v)/bytesPerToken + 1
	case []any:
		n := 0
		for _, each := range v {
			n += tokens(each)
		}
		return n
	case map[string]any:
		n := 4 // what the model's own form puts around a message
		for _, each := range v {
			n += tokens(each)
		}
		return n
	}
	return 0
}

// room is the questions that are being answered now.
type room struct {
	mu   sync.Mutex
	here []*one
}

func (r *room) count() int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return len(r.here)
}

// take puts o beside the others if it fits into contextTokens.
func (r *room) take(o *one, contextTokens int) bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	if len(r.here) > 0 {
		all := o.needs()
		for _, other := range r.here {
			all += other.needs()
		}
		if all > contextTokens {
			return false
		}
	}
	r.here = append(r.here, o)
	return true
}

func (r *room) leave(o *one) {
	r.mu.Lock()
	defer r.mu.Unlock()
	for i, other := range r.here {
		if other == o {
			r.here = append(r.here[:i], r.here[i+1:]...)
			return
		}
	}
}

// EngineSize asks the engine at base (GET /props). Not known is one place.
func EngineSize(ctx context.Context, base, key string) Size {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, strings.TrimSuffix(base, "/")+"/props", nil)
	if err != nil {
		return Size{Places: 1}
	}
	if key != "" {
		req.Header.Set("Authorization", "Bearer "+key)
	}
	resp, err := engine.Do(req)
	if err != nil {
		return Size{Places: 1}
	}
	defer resp.Body.Close()
	var said struct {
		Places   int `json:"total_slots"`
		Settings struct {
			Context int `json:"n_ctx"`
		} `json:"default_generation_settings"`
	}
	if resp.StatusCode != http.StatusOK || json.NewDecoder(io.LimitReader(resp.Body, 4<<20)).Decode(&said) != nil || said.Places < 1 || said.Settings.Context < 1 {
		return Size{Places: 1}
	}
	return Size{Places: said.Places, Context: said.Settings.Context}
}
