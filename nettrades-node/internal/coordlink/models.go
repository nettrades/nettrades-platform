// =============================================================================
// FILE: nettrades-node/internal/coordlink/models.go
// PURPOSE:
//
//	The models that this NODE gets from its Coordinator (#617, ADR-048
//	decision 5; src/core/node_models.py):
//
//	  List   POST /nodes/models       what the Coordinator offers
//	  File   POST /nodes/models/file  one model, by its SHA-256, from a byte on
//
//	Each request is signed like a heartbeat, on the same pinned connection.
//	Whoever calls File checks the SHA-256 of what arrives (internal/models).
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
	"fmt"
	"net/http"
	"time"
)

// Model is one that the Coordinator offers.
type Model struct {
	SHA256   string `json:"sha256"`
	Filename string `json:"filename"`
	Name     string `json:"name"`
	Quant    string `json:"quant"`
	Licence  string `json:"licence"`
	Size     int64  `json:"size_bytes"`
}

// Models asks the Coordinator for models.
type Models struct {
	enrolment Enrolment
	key       ed25519.PrivateKey
	client    *http.Client
}

// NewModels uses the enrolment's own connection: TLS that trusts only the
// Coordinator's authority. The whole of a file may take hours, so there is a
// limit for the beginning of an answer only.
func NewModels(e Enrolment, key ed25519.PrivateKey) (*Models, error) {
	client, err := ClientFor(e, 0)
	if err != nil {
		return nil, err
	}
	if t, ok := client.Transport.(*http.Transport); ok {
		t.ResponseHeaderTimeout = 60 * time.Second
		t.DisableCompression = true // byte positions count
	}
	return &Models{enrolment: e, key: key, client: client}, nil
}

// List returns what the Coordinator offers this NODE.
func (m *Models) List(parent context.Context) ([]Model, error) {
	ctx, cancel := context.WithTimeout(parent, 15*time.Second)
	defer cancel()
	body := []byte("{}")
	token, err := m.enrolment.sign(m.key, body)
	if err != nil {
		return nil, err
	}
	var answer struct {
		Models []Model `json:"models"`
	}
	if err := postJSON(ctx, m.client, m.enrolment.CoordinatorURL+"/nodes/models", body, token, &answer); err != nil {
		return nil, fmt.Errorf("the Coordinator didn't answer with its models: %w", err)
	}
	return answer.Models, nil
}

// File asks for the model from the byte start on. The caller reads the
// answer's status, and closes its body.
func (m *Models) File(ctx context.Context, sha256 string, start int64) (*http.Response, error) {
	body, _ := json.Marshal(map[string]any{"sha256": sha256, "start": start})
	token, err := m.enrolment.sign(m.key, body)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, m.enrolment.CoordinatorURL+"/nodes/models/file", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	return m.client.Do(req)
}
