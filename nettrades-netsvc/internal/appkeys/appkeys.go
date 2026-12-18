// =============================================================================
// FILE: nettrades-netsvc/internal/appkeys/appkeys.go
// PURPOSE:
//
//	Application keys for the NODE's local API (issue #178, proposed ADR-044
//	decision 1). Applications on the computer, such as editors and agent
//	tools, call the OpenAI-compatible API with their own key, which the
//	administrator can revoke at any time. The Launcher keeps its own token;
//	keys are only for applications.
//
//	- A key is "ntk_" + base64url(32 random bytes), 47 characters. It is
//	  shown once, when it is created, and never stored: the store keeps only
//	  its SHA-256 hash and its last 4 characters (to tell keys apart).
//	- Each key has a name, scopes (ScopeInference, ScopeModelsRead), an
//	  optional expiry and the time it was last used.
//	- The store is one JSON file in the daemon's data directory, readable
//	  only by the daemon's account (0600), written atomically (a temporary
//	  file, then a rename), so a crash never leaves half a file.
//	- Verify compares the hash of the presented key with every stored hash
//	  in constant time, and never stops early, so timing doesn't reveal
//	  which keys exist.
//	- A corrupt file is an error, never an empty store: an empty store
//	  would silently revoke every key.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package appkeys

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode"
)

// Scopes a key can hold.
const (
	ScopeInference  = "inference"   // POST /v1/chat/completions
	ScopeModelsRead = "models:read" // GET /v1/models
)

// Prefix starts every key, so the API can tell a key from the Launcher's
// token, and secret scanners can find a key that was pasted somewhere.
const Prefix = "ntk_"

var (
	// ErrInvalid: the key is unknown, revoked, expired or malformed. The
	// API answers 401, and doesn't say which.
	ErrInvalid = errors.New("appkeys: invalid key")
	// ErrScope: the key is valid but doesn't hold the scope the route needs.
	// The API answers 403.
	ErrScope = errors.New("appkeys: the key doesn't allow this")
	// ErrNotFound: no key has that ID.
	ErrNotFound = errors.New("appkeys: no such key")
)

var validScopes = map[string]bool{ScopeInference: true, ScopeModelsRead: true}

// lastUsedEvery limits how often Verify writes "last used" to disk: at most
// once a minute per key, so a busy application doesn't rewrite the file on
// every request. The value in memory is always current.
const lastUsedEvery = time.Minute

// Key is what is known about a key. It never holds the key itself, and the
// hash isn't exported, so it can't reach an API answer by mistake.
type Key struct {
	ID        string     `json:"id"`
	Name      string     `json:"name"`
	Last4     string     `json:"last4"`
	Scopes    []string   `json:"scopes"`
	Created   time.Time  `json:"created"`
	ExpiresAt *time.Time `json:"expires_at,omitempty"`
	LastUsed  *time.Time `json:"last_used,omitempty"`
}

// record is a Key as stored, with its hash.
type record struct {
	Key
	Hash string `json:"sha256"`
	// saved is the LastUsed value last written to disk.
	saved *time.Time
}

type file struct {
	Version int      `json:"version"`
	Keys    []record `json:"keys"`
}

// Store holds the keys of one NODE. It is safe for concurrent use.
type Store struct {
	mu   sync.Mutex
	path string
	keys []*record
	now  func() time.Time
}

// Open loads the store at path. A missing file is an empty store; a file
// that can't be read or parsed is an error.
func Open(path string) (*Store, error) {
	s := &Store{path: path, now: time.Now}
	b, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return s, nil
	}
	if err != nil {
		return nil, fmt.Errorf("appkeys: read %s: %w", path, err)
	}
	var f file
	if err := json.Unmarshal(b, &f); err != nil {
		return nil, fmt.Errorf("appkeys: %s is corrupt: %w", path, err)
	}
	for i := range f.Keys {
		r := f.Keys[i]
		if len(r.Hash) != sha256.Size*2 {
			return nil, fmt.Errorf("appkeys: %s is corrupt: key %q has no valid hash", path, r.ID)
		}
		r.saved = r.LastUsed
		s.keys = append(s.keys, &r)
	}
	return s, nil
}

// Create makes a key and returns it once, in plain text, with its record.
// expires may be nil (no expiry).
func (s *Store) Create(name string, scopes []string, expires *time.Time) (string, Key, error) {
	if err := checkName(name); err != nil {
		return "", Key{}, err
	}
	scopes, err := checkScopes(scopes)
	if err != nil {
		return "", Key{}, err
	}
	raw := make([]byte, 32)
	if _, err := rand.Read(raw); err != nil {
		return "", Key{}, fmt.Errorf("appkeys: random: %w", err)
	}
	plain := Prefix + base64.RawURLEncoding.EncodeToString(raw)
	id := make([]byte, 8)
	if _, err := rand.Read(id); err != nil {
		return "", Key{}, fmt.Errorf("appkeys: random: %w", err)
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	r := &record{
		Key: Key{
			ID: hex.EncodeToString(id), Name: name, Last4: plain[len(plain)-4:],
			Scopes: scopes, Created: s.now().UTC(), ExpiresAt: utc(expires),
		},
		Hash: hashOf(plain),
	}
	s.keys = append(s.keys, r)
	if err := s.saveLocked(); err != nil {
		s.keys = s.keys[:len(s.keys)-1]
		return "", Key{}, err
	}
	return plain, r.copyKey(), nil
}

// Verify checks a presented key for a scope. It returns ErrInvalid for an
// unknown, expired or malformed key, and ErrScope when the key is valid but
// lacks the scope. A valid use records "last used".
func (s *Store) Verify(presented, scope string) (Key, error) {
	sum := sha256.Sum256([]byte(presented))
	s.mu.Lock()
	defer s.mu.Unlock()

	var match *record
	for _, r := range s.keys {
		stored, err := hex.DecodeString(r.Hash)
		if err != nil {
			continue
		}
		// No early exit: every stored hash is compared.
		if subtle.ConstantTimeCompare(sum[:], stored) == 1 {
			match = r
		}
	}
	if match == nil || !strings.HasPrefix(presented, Prefix) {
		return Key{}, ErrInvalid
	}
	now := s.now().UTC()
	if match.ExpiresAt != nil && !now.Before(*match.ExpiresAt) {
		return Key{}, ErrInvalid
	}
	if !has(match.Scopes, scope) {
		return Key{}, ErrScope
	}
	match.LastUsed = &now
	if match.saved == nil || now.Sub(*match.saved) >= lastUsedEvery {
		// "Last used" is informative: a failed write doesn't refuse the
		// request, and the next use tries again.
		_ = s.saveLocked()
	}
	return match.copyKey(), nil
}

// List returns every key, oldest first, without hashes.
func (s *Store) List() []Key {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := make([]Key, 0, len(s.keys))
	for _, r := range s.keys {
		out = append(out, r.copyKey())
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Created.Before(out[j].Created) })
	return out
}

// Revoke deletes a key. From then on it gets ErrInvalid.
func (s *Store) Revoke(id string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	for i, r := range s.keys {
		if r.ID == id {
			kept := append(append([]*record{}, s.keys[:i]...), s.keys[i+1:]...)
			old := s.keys
			s.keys = kept
			if err := s.saveLocked(); err != nil {
				s.keys = old
				return err
			}
			return nil
		}
	}
	return ErrNotFound
}

// saveLocked writes the store atomically. The caller holds s.mu.
func (s *Store) saveLocked() error {
	f := file{Version: 1, Keys: make([]record, 0, len(s.keys))}
	for _, r := range s.keys {
		f.Keys = append(f.Keys, *r)
	}
	b, err := json.MarshalIndent(f, "", "  ")
	if err != nil {
		return err
	}
	dir := filepath.Dir(s.path)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return fmt.Errorf("appkeys: %w", err)
	}
	tmp, err := os.CreateTemp(dir, ".keys-*.tmp")
	if err != nil {
		return fmt.Errorf("appkeys: %w", err)
	}
	defer os.Remove(tmp.Name()) // no-op after a successful rename
	if err := tmp.Chmod(0o600); err != nil && !isWindows {
		tmp.Close()
		return fmt.Errorf("appkeys: %w", err)
	}
	if _, err := tmp.Write(b); err != nil {
		tmp.Close()
		return fmt.Errorf("appkeys: %w", err)
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return fmt.Errorf("appkeys: %w", err)
	}
	if err := tmp.Close(); err != nil {
		return fmt.Errorf("appkeys: %w", err)
	}
	if err := os.Rename(tmp.Name(), s.path); err != nil {
		return fmt.Errorf("appkeys: %w", err)
	}
	for _, r := range s.keys {
		r.saved = r.LastUsed
	}
	return nil
}

func (r *record) copyKey() Key {
	k := r.Key
	k.Scopes = append([]string(nil), r.Scopes...)
	if r.ExpiresAt != nil {
		t := *r.ExpiresAt
		k.ExpiresAt = &t
	}
	if r.LastUsed != nil {
		t := *r.LastUsed
		k.LastUsed = &t
	}
	return k
}

func hashOf(plain string) string {
	sum := sha256.Sum256([]byte(plain))
	return hex.EncodeToString(sum[:])
}

// checkName allows 1 to 64 printable characters, so a name can't break the
// Launcher's list or the logs.
func checkName(name string) error {
	if name == "" || len([]rune(name)) > 64 {
		return errors.New("appkeys: a name needs 1 to 64 characters")
	}
	for _, c := range name {
		if !unicode.IsPrint(c) {
			return errors.New("appkeys: a name can't contain control characters")
		}
	}
	return nil
}

// checkScopes requires at least one scope, each known; duplicates are
// dropped and the result is sorted.
func checkScopes(scopes []string) ([]string, error) {
	if len(scopes) == 0 {
		return nil, errors.New("appkeys: a key needs at least one scope")
	}
	seen := map[string]bool{}
	var out []string
	for _, sc := range scopes {
		if !validScopes[sc] {
			return nil, fmt.Errorf("appkeys: unknown scope %q", sc)
		}
		if !seen[sc] {
			seen[sc] = true
			out = append(out, sc)
		}
	}
	sort.Strings(out)
	return out, nil
}

func has(list []string, v string) bool {
	for _, x := range list {
		if x == v {
			return true
		}
	}
	return false
}

func utc(t *time.Time) *time.Time {
	if t == nil {
		return nil
	}
	u := t.UTC()
	return &u
}
