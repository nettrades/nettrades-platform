// =============================================================================
// FILE: nettrades-node/internal/agent/record.go
// PURPOSE:
//
//	What the assistant's tools may look into, and the record of what they did
//	(#645, ADR-050 decision 3), in the NODE's database.
//
//	- The folders: none at first, and the tools are off while there is none.
//	  The disk itself, a folder that has the person's home or the NODE's own
//	  data in it, and the NODE's data can't be chosen.
//	- The record: each call before it runs, with a digest of its arguments.
//	  A call that can't be recorded doesn't run. It is kept for 90 days.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package agent

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

const (
	// MaxFolders that a person can choose.
	MaxFolders = 20
	keepCalls  = 90 * 24 * time.Hour
	// MaxCalls is how much of the record one answer has.
	MaxCalls = 500
)

// ErrFolder: a folder can't be chosen. The text says why.
var ErrFolder = errors.New("this folder can't be chosen")

// Call is one line of the record.
type Call struct {
	At        time.Time `json:"at"`
	Run       string    `json:"run"`
	Caller    string    `json:"caller"`
	Tool      string    `json:"tool"`
	Arguments string    `json:"arguments_sha256"`
	Decision  string    `json:"decision"`
}

// Record is the folders and the calls in the database.
type Record struct {
	db *store.DB
	// Never are places that can't be chosen, nor what has them in it: the
	// NODE's own data.
	never []string
	// home itself can't be chosen; a folder in it can.
	home string
	now  func() time.Time
}

// NewRecord uses db. dataDir is the NODE's own directory.
func NewRecord(db *store.DB, dataDir string) *Record {
	home, _ := os.UserHomeDir()
	return &Record{db: db, never: []string{dataDir}, home: home, now: time.Now}
}

// Folders are the chosen ones, with a name of its own for each.
func (r *Record) Folders(ctx context.Context) ([]Folder, error) {
	rows, err := r.db.QueryContext(ctx, "SELECT path, changes FROM agent_folder ORDER BY added_at, path")
	if err != nil {
		return nil, fmt.Errorf("agent: %w", err)
	}
	defer rows.Close()
	out := []Folder{}
	used := map[string]bool{}
	for rows.Next() {
		var p string
		var changes bool
		if err := rows.Scan(&p, &changes); err != nil {
			return nil, fmt.Errorf("agent: %w", err)
		}
		// The name is also a part of a path that the model writes.
		base := strings.TrimLeft(filepath.Base(p), ".")
		name := base
		for n := 2; name == "" || used[name]; n++ {
			name = fmt.Sprintf("%s-%d", base, n)
		}
		used[name] = true
		out = append(out, Folder{Name: name, Path: p, Changes: changes})
	}
	return out, rows.Err()
}

// Choose replaces the chosen folders. One that was chosen before keeps whether
// its files may be changed; in a new one they may not.
func (r *Record) Choose(ctx context.Context, paths []string) error {
	if len(paths) > MaxFolders {
		return fmt.Errorf("%w: there can be %d", ErrFolder, MaxFolders)
	}
	real := make([]string, 0, len(paths))
	for _, p := range paths {
		at, err := r.check(p)
		if err != nil {
			return err
		}
		if !slices.Contains(real, at) {
			real = append(real, at)
		}
	}
	return r.db.Do(ctx, func(tx *sql.Tx) error {
		stay, _ := json.Marshal(real)
		if _, err := tx.ExecContext(ctx, "DELETE FROM agent_folder WHERE path NOT IN (SELECT value FROM json_each(?))", string(stay)); err != nil {
			return err
		}
		for i, p := range real {
			if _, err := tx.ExecContext(ctx, "INSERT INTO agent_folder (path, added_at) VALUES (?, ?) ON CONFLICT (path) DO UPDATE SET added_at = excluded.added_at",
				p, r.now().UnixMilli()+int64(i)); err != nil {
				return err
			}
		}
		return nil
	})
}

// Change says in which of the chosen folders files may be changed, after asking
// the person each time: in these and no others.
func (r *Record) Change(ctx context.Context, paths []string) error {
	return r.db.Do(ctx, func(tx *sql.Tx) error {
		if _, err := tx.ExecContext(ctx, "UPDATE agent_folder SET changes = 0"); err != nil {
			return err
		}
		for _, p := range paths {
			done, err := tx.ExecContext(ctx, "UPDATE agent_folder SET changes = 1 WHERE path = ?", where(p))
			if err != nil {
				return err
			}
			if n, err := done.RowsAffected(); err != nil || n == 0 {
				return fmt.Errorf("%w: %q isn't one of the chosen folders", ErrFolder, p)
			}
		}
		return nil
	})
}

// check is where the folder really is, when it may be chosen.
func (r *Record) check(p string) (string, error) {
	if !filepath.IsAbs(p) {
		return "", fmt.Errorf("%w: %q isn't a complete path", ErrFolder, p)
	}
	real, err := filepath.EvalSymlinks(p)
	if errors.Is(err, os.ErrPermission) {
		return "", fmt.Errorf("%w: the NODE may not open %q", ErrFolder, p)
	}
	if err != nil {
		return "", fmt.Errorf("%w: %q isn't there", ErrFolder, p)
	}
	if info, err := os.Stat(real); err != nil || !info.IsDir() {
		return "", fmt.Errorf("%w: %q isn't a folder", ErrFolder, p)
	}
	if filepath.Dir(real) == real {
		return "", fmt.Errorf("%w: %q is a whole disk; choose a folder on it", ErrFolder, p)
	}
	if r.home != "" && within(where(r.home), real) {
		return "", fmt.Errorf("%w: %q has all your files and settings in it; choose a folder in it", ErrFolder, p)
	}
	for _, never := range r.never {
		if n := where(never); within(real, n) || within(n, real) {
			return "", fmt.Errorf("%w: NETTRADES keeps its own data in %q", ErrFolder, p)
		}
	}
	return real, nil
}

func where(p string) string {
	if real, err := filepath.EvalSymlinks(p); err == nil {
		return real
	}
	return filepath.Clean(p)
}

// within: p is dir, or somewhere in it.
func within(p, dir string) bool {
	if runtime.GOOS != "linux" { // capitals don't matter there
		p, dir = strings.ToLower(p), strings.ToLower(dir)
	}
	rel, err := filepath.Rel(dir, p)
	return err == nil && filepath.IsLocal(rel)
}

// Digest of the arguments of a call.
func Digest(arguments []byte) string {
	sum := sha256.Sum256(arguments)
	return hex.EncodeToString(sum[:])
}

// Add writes a call down, and removes those that are too old.
func (r *Record) Add(ctx context.Context, c Call) error {
	now := r.now()
	return r.db.Do(ctx, func(tx *sql.Tx) error {
		if _, err := tx.ExecContext(ctx, "DELETE FROM agent_call WHERE at < ?", now.Add(-keepCalls).UnixMilli()); err != nil {
			return err
		}
		_, err := tx.ExecContext(ctx, "INSERT INTO agent_call (at, run, caller, tool, arguments, decision) VALUES (?, ?, ?, ?, ?, ?)",
			now.UnixMilli(), c.Run, c.Caller, c.Tool, c.Arguments, c.Decision)
		return err
	})
}

// Calls are the last ones, the newest first.
func (r *Record) Calls(ctx context.Context) ([]Call, error) {
	rows, err := r.db.QueryContext(ctx, "SELECT at, run, caller, tool, arguments, decision FROM agent_call ORDER BY id DESC LIMIT ?", MaxCalls)
	if err != nil {
		return nil, fmt.Errorf("agent: %w", err)
	}
	defer rows.Close()
	out := []Call{}
	for rows.Next() {
		var c Call
		var at int64
		if err := rows.Scan(&at, &c.Run, &c.Caller, &c.Tool, &c.Arguments, &c.Decision); err != nil {
			return nil, fmt.Errorf("agent: %w", err)
		}
		c.At = time.UnixMilli(at).UTC()
		out = append(out, c)
	}
	return out, rows.Err()
}
