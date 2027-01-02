// =============================================================================
// FILE: nettrades-node/internal/preset/preset.go
// PURPOSE:
//
//	Instructions for the model that a person saves under a name and chooses
//	for a conversation (#296), such as "Answer in simple English".
//
//	- They stay on this computer, and are encrypted there: they can say as
//	  much about a person as a conversation does.
//	- A conversation keeps a copy of the ones it began with
//	  (internal/history). So changing or deleting saved ones changes no
//	  conversation, and an old one still says what the model was told.
//	- They give the model no right. What it may do with files, programs and
//	  connected systems is decided elsewhere and asked for there.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

// Package preset keeps saved instructions.
package preset

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

const (
	// MaxName is how many characters a name has at most.
	MaxName = 80
	// MaxText is how many characters the instructions have at most. They take
	// room in the context of the model with every question.
	MaxText = 20_000
	// Most is how many can be saved.
	Most = 200
)

var (
	// ErrInvalid: this can't be saved. Its text says why.
	ErrInvalid = errors.New("these instructions can't be saved")
	// ErrNotFound: there are none with this id, or not any more.
	ErrNotFound = errors.New("there are no such saved instructions")
)

// Instructions are a name and what the model is told.
type Instructions struct {
	Name string `json:"name"`
	Text string `json:"text"`
}

// Clean gives them as they are kept, or says what is wrong with them.
func (i Instructions) Clean() (Instructions, error) {
	// A name is one line, without what a screen doesn't show.
	name := strings.Map(func(r rune) rune {
		if unicode.IsPrint(r) || unicode.IsSpace(r) {
			return r
		}
		return -1
	}, i.Name)
	out := Instructions{Name: strings.Join(strings.Fields(name), " "), Text: strings.TrimSpace(i.Text)}
	switch {
	case out.Name == "":
		return out, fmt.Errorf("%w: they need a name", ErrInvalid)
	case utf8.RuneCountInString(out.Name) > MaxName:
		return out, fmt.Errorf("%w: the name has more than %d characters", ErrInvalid, MaxName)
	case out.Text == "":
		return out, fmt.Errorf("%w: they are empty", ErrInvalid)
	case utf8.RuneCountInString(out.Text) > MaxText:
		return out, fmt.Errorf("%w: they have more than %d characters", ErrInvalid, MaxText)
	}
	return out, nil
}

// Preset is one that is saved.
type Preset struct {
	ID string `json:"id"`
	Instructions
	ChangedAt time.Time `json:"changed_at"`
}

// Vault encrypts with the key of this computer (internal/history).
type Vault interface {
	Seal(ctx context.Context, text []byte, place string) ([]byte, error)
	Open(ctx context.Context, sealed []byte, place string) ([]byte, error)
}

// Store holds the saved ones. It is safe for concurrent use.
type Store struct {
	db    *store.DB
	vault Vault
}

func New(db *store.DB, vault Vault) *Store { return &Store{db: db, vault: vault} }

var validID = regexp.MustCompile(`^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)

func place(id string) string { return "preset/" + id }

// List gives all of them by their names. When the key can't be read now that is
// an error, and never an empty list.
func (s *Store) List(ctx context.Context) ([]Preset, error) {
	type row struct {
		id   string
		body []byte
		at   int64
	}
	var all []row
	rows, err := s.db.QueryContext(ctx, "SELECT id, body, changed_at FROM preset")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var r row
		if err := rows.Scan(&r.id, &r.body, &r.at); err != nil {
			return nil, err
		}
		all = append(all, r)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	// Opening asks for the key, which reads the database too: not while the
	// rows are still being read.
	rows.Close()
	out := make([]Preset, 0, len(all))
	for _, r := range all {
		p := Preset{ID: r.id, ChangedAt: time.UnixMilli(r.at).UTC()}
		text, err := s.vault.Open(ctx, r.body, place(r.id))
		if err != nil {
			return nil, err
		}
		if err := json.Unmarshal(text, &p.Instructions); err != nil {
			return nil, err
		}
		out = append(out, p)
	}
	slices.SortFunc(out, func(a, b Preset) int {
		if c := strings.Compare(strings.ToLower(a.Name), strings.ToLower(b.Name)); c != 0 {
			return c
		}
		return strings.Compare(a.ID, b.ID)
	})
	return out, nil
}

// Put saves one under the id that the caller made, or replaces it. Doing it
// again changes nothing, so a caller that got no answer can repeat it.
func (s *Store) Put(ctx context.Context, id string, i Instructions) (Preset, error) {
	if !validID.MatchString(id) {
		return Preset{}, fmt.Errorf("%w: they need a UUID as their id", ErrInvalid)
	}
	i, err := i.Clean()
	if err != nil {
		return Preset{}, err
	}
	text, err := json.Marshal(i)
	if err != nil {
		return Preset{}, err
	}
	body, err := s.vault.Seal(ctx, text, place(id))
	if err != nil {
		return Preset{}, err
	}
	now := time.Now().UTC().Truncate(time.Millisecond)
	replaced := false
	err = s.db.Do(ctx, func(tx *sql.Tx) error {
		var others, same int
		if err := tx.QueryRowContext(ctx, "SELECT count(*) FILTER (WHERE id <> ?), count(*) FILTER (WHERE id = ?) FROM preset", id, id).Scan(&others, &same); err != nil {
			return err
		}
		if others >= Most {
			return fmt.Errorf("%w: there are %d already. Delete some first", ErrInvalid, others)
		}
		replaced = same > 0
		_, err := tx.ExecContext(ctx, "INSERT INTO preset (id, body, changed_at) VALUES (?, ?, ?)"+
			" ON CONFLICT (id) DO UPDATE SET body = excluded.body, changed_at = excluded.changed_at", id, body, now.UnixMilli())
		return err
	})
	if err == nil && replaced {
		err = s.db.Settle(ctx) // the old text is gone from the file too
	}
	return Preset{ID: id, Instructions: i, ChangedAt: now}, err
}

// Delete removes one for good. Conversations keep their copy.
func (s *Store) Delete(ctx context.Context, id string) error {
	r, err := s.db.ExecContext(ctx, "DELETE FROM preset WHERE id = ?", id)
	if err != nil {
		return err
	}
	if n, err := r.RowsAffected(); err != nil || n == 0 {
		return errors.Join(err, ErrNotFound)
	}
	return s.db.Settle(ctx)
}
