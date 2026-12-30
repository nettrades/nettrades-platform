// =============================================================================
// FILE: nettrades-node/internal/appkeys/appkeys.go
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
//	- Each key has a name, scopes (ScopeInference, ScopeAgents,
//	  ScopeModelsRead), an
//	  optional expiry and the time it was last used.
//	- The keys are in the NODE's database (internal/store, #9). Up to
//	  then they were in a file, keys.json: Open takes them over once and
//	  removes the file.
//	- Verify compares the hash of the presented key with every stored hash
//	  in constant time, and never stops early, so timing doesn't reveal
//	  which keys exist.
//	- Keys that can't be read are an error, never an empty store: an empty
//	  store would silently revoke every key.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package appkeys

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

// Scopes a key can hold.
const (
	ScopeInference  = "inference"   // POST /v1/chat/completions
	ScopeAgents     = "agents"      // and the NODE's own tools in a request (#645)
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

var validScopes = map[string]bool{ScopeInference: true, ScopeAgents: true, ScopeModelsRead: true}

// lastUsedEvery limits how often Verify writes "last used" to disk: at most
// once a minute per key, not on every request of a busy application. The value in memory is always current.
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
	// saved is the LastUsed value last written to the database.
	saved *time.Time
}

// Store holds the keys of one NODE. It is safe for concurrent use.
type Store struct {
	mu   sync.Mutex
	db   *store.DB
	keys []*record
	now  func() time.Time
}

// Open reads the keys from db. file is where they were kept before (keys.json).
func Open(ctx context.Context, db *store.DB, file string) (*Store, error) {
	if err := takeOver(ctx, db, file); err != nil {
		return nil, err
	}
	s := &Store{db: db, now: time.Now}
	rows, err := db.QueryContext(ctx, "SELECT id, name, last4, scopes, sha256, created_at, expires_at, last_used FROM app_key ORDER BY created_at, id")
	if err != nil {
		return nil, fmt.Errorf("appkeys: %w", err)
	}
	defer rows.Close()
	for rows.Next() {
		var r record
		var scopes string
		var created int64
		var expires, used sql.NullInt64
		if err := rows.Scan(&r.ID, &r.Name, &r.Last4, &scopes, &r.Hash, &created, &expires, &used); err != nil {
			return nil, fmt.Errorf("appkeys: %w", err)
		}
		r.Scopes, r.Created = strings.Fields(scopes), time.UnixMilli(created).UTC()
		r.ExpiresAt, r.LastUsed = moment(expires), moment(used)
		r.saved = r.LastUsed
		s.keys = append(s.keys, &r)
	}
	return s, rows.Err()
}

// takeOver moves the keys of the file into the database, once. The database
// remembers it, so a file that couldn't be removed never brings back a key
// that was revoked since.
func takeOver(ctx context.Context, db *store.DB, file string) error {
	b, err := os.ReadFile(file)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return fmt.Errorf("appkeys: read %s: %w", file, err)
	}
	const note = "keys-taken-over"
	err = db.Do(ctx, func(tx *sql.Tx) error {
		if done, err := store.Note(ctx, tx, note); err != nil || done != "" {
			return err
		}
		var old struct {
			Keys []record `json:"keys"`
		}
		if err := json.Unmarshal(b, &old); err != nil {
			return fmt.Errorf("%s is corrupt: %w", file, err)
		}
		for i := range old.Keys {
			if err := insert(ctx, tx, &old.Keys[i]); err != nil {
				return fmt.Errorf("%s: key %q: %w", file, old.Keys[i].ID, err)
			}
		}
		return store.SetNote(ctx, tx, note, "yes")
	})
	if err == nil {
		err = db.Settle(ctx)
	}
	if err != nil {
		return fmt.Errorf("appkeys: %w", err)
	}
	_ = os.Remove(file) // the note says that it no longer counts
	return nil
}

func insert(ctx context.Context, tx *sql.Tx, r *record) error {
	_, err := tx.ExecContext(ctx, "INSERT INTO app_key (id, name, last4, scopes, sha256, created_at, expires_at, last_used)"+
		" VALUES (?, ?, ?, ?, ?, ?, ?, ?)", r.ID, r.Name, r.Last4, strings.Join(r.Scopes, " "), r.Hash,
		r.Created.UnixMilli(), millis(r.ExpiresAt), millis(r.LastUsed))
	return err
}

func millis(t *time.Time) sql.NullInt64 {
	if t == nil {
		return sql.NullInt64{}
	}
	return sql.NullInt64{Int64: t.UnixMilli(), Valid: true}
}

func moment(ms sql.NullInt64) *time.Time {
	if !ms.Valid {
		return nil
	}
	t := time.UnixMilli(ms.Int64).UTC()
	return &t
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
	ctx := context.Background()
	err = s.db.Do(ctx, func(tx *sql.Tx) error { return insert(ctx, tx, r) })
	if err != nil {
		return "", Key{}, fmt.Errorf("appkeys: %w", err)
	}
	s.keys = append(s.keys, r)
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
		if _, err := s.db.Exec("UPDATE app_key SET last_used = ? WHERE id = ?", now.UnixMilli(), match.ID); err == nil {
			match.saved = &now
		}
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
			if _, err := s.db.Exec("DELETE FROM app_key WHERE id = ?", id); err != nil {
				return fmt.Errorf("appkeys: %w", err)
			}
			s.keys = append(append([]*record{}, s.keys[:i]...), s.keys[i+1:]...)
			// Also after a power cut the key stays revoked.
			return s.db.Settle(context.Background())
		}
	}
	return ErrNotFound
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
