// =============================================================================
// FILE: nettrades-node/internal/wgtunnel/state.go
// PURPOSE:
//   What the tunnel tells about itself. The service writes it to a file that
//   every program on the computer may read (it holds no secret), because only
//   root may ask the kernel, and the NODE's own service often isn't root.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package wgtunnel

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"time"
)

// Status is the answer of GET /v1/wireguard. The first three fields mean the
// same on every system.
type Status struct {
	Installed bool   `json:"installed"`
	Running   bool   `json:"running"`
	State     string `json:"state"`

	// Connected: the Coordinator has answered in the last three minutes.
	Connected     bool       `json:"connected"`
	Address       string     `json:"address,omitempty"`
	Endpoint      string     `json:"endpoint,omitempty"`
	Network       string     `json:"network,omitempty"`
	PublicKey     string     `json:"public_key,omitempty"`
	LastHandshake *time.Time `json:"last_handshake,omitempty"`
	ReceivedBytes int64      `json:"received_bytes"`
	SentBytes     int64      `json:"sent_bytes"`
	Note          string     `json:"note,omitempty"`
	UpdatedAt     time.Time  `json:"updated_at,omitzero"`
}

// fresh is how long a report counts. The service writes one every few seconds.
const fresh = 45 * time.Second

// writeStatus replaces the report as a whole.
func writeStatus(file string, s Status) error {
	b, err := json.Marshal(s)
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(file), ".status-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err = tmp.Write(b); err == nil {
		err = tmp.Chmod(0o644)
	}
	if e := tmp.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	return os.Rename(tmp.Name(), file)
}

// ReadStatus gives the last report. Without one, or with one that is too old,
// the tunnel isn't running.
func ReadStatus(file string, installed bool, now time.Time) (Status, error) {
	off := Status{Installed: installed, State: "not_installed"}
	if installed {
		off.State = "stopped"
	}
	b, err := os.ReadFile(file)
	if errors.Is(err, os.ErrNotExist) {
		return off, nil
	}
	if err != nil {
		return off, err
	}
	var s Status
	if err := json.Unmarshal(b, &s); err != nil || now.Sub(s.UpdatedAt) > fresh {
		return off, nil
	}
	s.Installed = installed
	return s, nil
}
