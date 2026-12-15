// =============================================================================
// FILE: nettrades-netsvc/internal/secrets/secrets.go
// PURPOSE:
//   Holds the daemon API bearer token in the OS keychain (issue #70):
//     macOS    Keychain        via /usr/bin/security
//     Linux    Secret Service  via secret-tool (libsecret)
//     Windows  DPAPI           (CryptProtectData, current-user scope)
//   If the OS store is unavailable (headless Linux, no secret service) the
//   token falls back to a 0600 file in the user config directory, and
//   Backend() says so, so the Launcher and the logs can tell the user the
//   token is not in a keychain. The token is never written to .env
//   (README-AGENT rules 18 and 24).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package secrets

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

const (
	Service = "ai.nettrades.node"
	Account = "daemon-api-token"
)

// ErrNotFound means the store works but holds no token yet.
var ErrNotFound = errors.New("secrets: token not found")

// Store is one place a token can live.
type Store interface {
	Name() string
	Get() (string, error)
	Set(token string) error
}

// NewToken returns 32 random bytes, hex encoded.
func NewToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", fmt.Errorf("secrets: random: %w", err)
	}
	return hex.EncodeToString(b), nil
}

// LoadOrCreate returns the stored token, creating and storing one on first
// run. Stores are tried in order; the first that can Set wins. It returns the
// name of the store that holds the token.
func LoadOrCreate(stores ...Store) (token, backend string, err error) {
	for _, s := range stores {
		if t, gerr := s.Get(); gerr == nil && t != "" {
			return t, s.Name(), nil
		}
	}
	token, err = NewToken()
	if err != nil {
		return "", "", err
	}
	var errs []string
	for _, s := range stores {
		if serr := s.Set(token); serr != nil {
			errs = append(errs, s.Name()+": "+serr.Error())
			continue
		}
		return token, s.Name(), nil
	}
	return "", "", fmt.Errorf("secrets: no store could save the token: %s", strings.Join(errs, "; "))
}

// FileStore is the fallback: a 0600 file. It is last in the chain.
type FileStore struct{ Path string }

func (f FileStore) Name() string { return "file" }

func (f FileStore) Get() (string, error) {
	b, err := os.ReadFile(f.Path)
	if os.IsNotExist(err) {
		return "", ErrNotFound
	}
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(b)), nil
}

func (f FileStore) Set(token string) error {
	if err := os.MkdirAll(filepath.Dir(f.Path), 0o700); err != nil {
		return err
	}
	// Write to a temp file in the same directory, then rename, so a crash
	// never leaves a half-written token.
	tmp, err := os.CreateTemp(filepath.Dir(f.Path), ".token-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if err := tmp.Chmod(0o600); err != nil {
		tmp.Close()
		return err
	}
	if _, err := tmp.WriteString(token + "\n"); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), f.Path)
}

// DefaultFilePath is the fallback token location.
func DefaultFilePath() (string, error) {
	d, err := os.UserConfigDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(d, "NETTRADES", "node-token"), nil
}

// Default returns the production store chain for this OS.
func Default() ([]Store, error) {
	fp, err := DefaultFilePath()
	if err != nil {
		return nil, err
	}
	chain := osStores()
	return append(chain, FileStore{Path: fp}), nil
}
