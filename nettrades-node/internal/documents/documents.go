// =============================================================================
// FILE: nettrades-node/internal/documents/documents.go
// PURPOSE:
//
//	The documents that the person added for the assistant (#647): kept in
//	the NODE's own database, encrypted, and found without a network.
//
//	The file itself isn't kept, only its text in passages. A passage that is
//	found is read from the database at that moment, so what was removed is
//	never found again, also not by a search that had begun before.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package documents

import (
	"context"
	"crypto/rand"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"path"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

const (
	MaxDocuments = 1000
	MaxPassages  = 40_000 // of all documents, about 10,000 pages
	MaxFound     = 20
	idle         = 10 * time.Minute // then the words leave the memory
)

var (
	// ErrNotFound: there is no such document or passage, or not any more.
	ErrNotFound = errors.New("there is no such document, or it was removed")
	// ErrDamaged: a document can't be decrypted. List has it without a name.
	ErrDamaged = errors.New("a document can't be read any more: remove the one without a name, and add it again")
	// ErrFull: there is no room for this one.
	ErrFull = errors.New("there is no room for this document; remove others first")
)

// Vault encrypts a text for a place, and gives it back.
type Vault interface {
	Seal(ctx context.Context, text []byte, place string) ([]byte, error)
	Open(ctx context.Context, sealed []byte, place string) ([]byte, error)
}

// Document is one as the person sees it.
type Document struct {
	ID       string    `json:"id"`
	Name     string    `json:"name"` // empty when it can't be decrypted now
	Size     int64     `json:"size"`
	Passages int       `json:"passages"`
	AddedAt  time.Time `json:"added_at"`
}

// Passage is a piece of a document: what a source leads to.
type Passage struct {
	Document string `json:"document"`
	Name     string `json:"name"`
	Number   int    `json:"passage"` // from 1
	Part
}

// Store holds the documents of one NODE. It is safe for concurrent use.
type Store struct {
	db    *store.DB
	vault Vault

	// PDF reads a PDF file (internal/pdf).
	PDF func(ctx context.Context, file []byte) ([]Part, error)
	// Meaning finds passages by what they mean too; nil: by their words only.
	Meaning Meaning
	// Paused: nothing is learned now, because the person wants the computer for
	// something else (#173). nil: never. Set before Learn begins.
	Paused func() bool
	wake   chan struct{}

	mu      sync.Mutex
	words   map[string]*words      // of each document that was searched
	vectors map[string][][]float32 // of its first passages
	timer   *time.Timer
}

func New(db *store.DB, vault Vault) *Store {
	return &Store{db: db, vault: vault, wake: make(chan struct{}, 1)}
}

func namePlace(id string) string        { return "document/" + id + "/name" }
func textPlace(id string, n int) string { return fmt.Sprintf("document/%s/%d", id, n) }

// clean is a name without a path and without what a screen doesn't show.
func clean(name string) string {
	name = name[strings.LastIndexAny(name, `/\`)+1:]
	return heading(strings.Map(func(r rune) rune {
		if unicode.IsPrint(r) || r == ' ' {
			return r
		}
		return -1
	}, name))
}

func (s *Store) read(ctx context.Context, name string, file []byte) ([]Part, error) {
	var pdf func([]byte) ([]Part, error)
	if s.PDF != nil {
		pdf = func(file []byte) ([]Part, error) { return s.PDF(ctx, file) }
	}
	return read(name, file, pdf)
}

// Parts gives the text of a file that goes with one question (#296), and keeps
// nothing. A file with another ending, such as a program or a list of settings,
// is taken when it is text.
func (s *Store) Parts(ctx context.Context, name string, file []byte) ([]Part, error) {
	if name = clean(name); name == "" {
		return nil, unreadable("it has no name")
	}
	if !slices.Contains(Kinds, strings.ToLower(path.Ext(name))) {
		if _, ok := Text(file); !ok {
			return nil, unreadable("only PDF, office documents and text files can be read")
		}
		name += ".txt"
	}
	return s.read(ctx, name, file)
}

// Add reads a file and keeps its text.
func (s *Store) Add(ctx context.Context, name string, file []byte) (Document, error) {
	if name = clean(name); name == "" {
		return Document{}, unreadable("it has no name")
	}
	parts, err := s.read(ctx, name, file)
	if err != nil {
		return Document{}, err
	}
	cut := Cut(parts)
	raw := make([]byte, 16)
	if _, err := rand.Read(raw); err != nil {
		return Document{}, err
	}
	d := Document{ID: hex.EncodeToString(raw), Name: name, Size: int64(len(file)), Passages: len(cut), AddedAt: time.Now().UTC().Truncate(time.Millisecond)}
	// Encrypted before the database is asked: this can wait for a keychain.
	sealedName, err := s.vault.Seal(ctx, []byte(name), namePlace(d.ID))
	if err != nil {
		return Document{}, err
	}
	sealed := make([][]byte, len(cut))
	for i, p := range cut {
		text, err := json.Marshal(p)
		if err != nil {
			return Document{}, err
		}
		if sealed[i], err = s.vault.Seal(ctx, text, textPlace(d.ID, i+1)); err != nil {
			return Document{}, err
		}
	}
	err = s.db.Do(ctx, func(tx *sql.Tx) error {
		var documents, passages int
		if err := tx.QueryRowContext(ctx, "SELECT count(*), coalesce(sum(passages), 0) FROM document").Scan(&documents, &passages); err != nil {
			return err
		}
		if documents >= MaxDocuments || passages+len(cut) > MaxPassages {
			return ErrFull
		}
		if _, err := tx.ExecContext(ctx, "INSERT INTO document (id, name, size, passages, added_at) VALUES (?, ?, ?, ?, ?)",
			d.ID, sealedName, d.Size, d.Passages, d.AddedAt.UnixMilli()); err != nil {
			return err
		}
		insert, err := tx.PrepareContext(ctx, "INSERT INTO document_passage (document, number, text) VALUES (?, ?, ?)")
		if err != nil {
			return err
		}
		defer insert.Close()
		for i, text := range sealed {
			if _, err := insert.ExecContext(ctx, d.ID, i+1, text); err != nil {
				return err
			}
		}
		return nil
	})
	if err != nil {
		return Document{}, err
	}
	s.Wake()
	return d, nil
}

// List gives every document, the newest first. One whose name can't be
// decrypted is there without it, so that it can be removed.
func (s *Store) List(ctx context.Context) ([]Document, error) {
	out := []Document{}
	var names [][]byte
	err := s.db.Do(ctx, func(tx *sql.Tx) error {
		rows, err := tx.QueryContext(ctx, "SELECT id, name, size, passages, added_at FROM document ORDER BY added_at DESC, id")
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var d Document
			var name []byte
			var at int64
			if err := rows.Scan(&d.ID, &name, &d.Size, &d.Passages, &at); err != nil {
				return err
			}
			d.AddedAt = time.UnixMilli(at).UTC()
			out, names = append(out, d), append(names, name)
		}
		return rows.Err()
	})
	if err != nil {
		return nil, err
	}
	for i := range out {
		if name, err := s.vault.Open(ctx, names[i], namePlace(out[i].ID)); err == nil {
			out[i].Name = string(name)
		}
	}
	return out, ctx.Err()
}

// Remove deletes a document for good, also from the free space of the file.
// It needs no key.
func (s *Store) Remove(ctx context.Context, id string) error {
	err := s.db.Do(ctx, func(tx *sql.Tx) error {
		for _, table := range []string{"document_vector", "document_passage"} {
			if _, err := tx.ExecContext(ctx, "DELETE FROM "+table+" WHERE document = ?", id); err != nil {
				return err
			}
		}
		r, err := tx.ExecContext(ctx, "DELETE FROM document WHERE id = ?", id)
		if err != nil {
			return err
		}
		if n, _ := r.RowsAffected(); n == 0 {
			return ErrNotFound
		}
		return nil
	})
	if err != nil {
		return err
	}
	s.mu.Lock()
	delete(s.words, id)
	delete(s.vectors, id)
	s.mu.Unlock()
	return s.db.Settle(ctx)
}

// Passage gives one passage of a document.
func (s *Store) Passage(ctx context.Context, id string, number int) (Passage, error) {
	var name, text []byte
	err := s.db.Do(ctx, func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx, "SELECT d.name, p.text FROM document d JOIN document_passage p ON p.document = d.id WHERE d.id = ? AND p.number = ?", id, number).Scan(&name, &text)
	})
	if errors.Is(err, sql.ErrNoRows) {
		err = ErrNotFound
	}
	if err != nil {
		return Passage{}, err
	}
	p := Passage{Document: id, Number: number}
	if name, err = s.vault.Open(ctx, name, namePlace(id)); err != nil {
		return Passage{}, err
	}
	p.Name = string(name)
	p.Part, err = s.open(ctx, id, number, text)
	return p, err
}

func (s *Store) open(ctx context.Context, id string, number int, sealed []byte) (p Part, err error) {
	text, err := s.vault.Open(ctx, sealed, textPlace(id, number))
	if err == nil {
		err = json.Unmarshal(text, &p)
	}
	return p, err
}

// Search gives the passages that say most about a question, the best first.
// meaning: they were looked for by meaning too, and not only by their words.
func (s *Store) Search(ctx context.Context, question string, limit int) (out []Passage, meaning bool, err error) {
	limit = min(max(limit, 1), MaxFound)
	found, err := s.rank(ctx, question)
	if err != nil {
		return nil, false, err
	}
	if s.Meaning != nil && s.Meaning.Ready() {
		// When this fails, the words are still a good answer.
		short, stop := context.WithTimeout(ctx, questionTime)
		vector, err := s.Meaning.Question(short, question)
		stop()
		if err == nil {
			meant, err := s.nearest(ctx, vector)
			if err != nil {
				return nil, false, err
			}
			found, meaning = together(found, meant), true
		}
		if ctx.Err() != nil {
			return nil, false, ctx.Err()
		}
	}
	out = []Passage{}
	for _, f := range found {
		if len(out) == limit {
			break
		}
		p, err := s.Passage(ctx, f.document, f.number)
		if errors.Is(err, ErrNotFound) {
			continue // removed a moment ago
		}
		if err != nil {
			return nil, false, err
		}
		out = append(out, p)
	}
	return out, meaning, nil
}

func (s *Store) rank(ctx context.Context, question string) ([]hit, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.load(ctx); err != nil {
		return nil, err
	}
	found := rank(s.words, question)
	slices.SortFunc(found, order)
	return found, nil
}

// load brings the words in the memory to what is in the database now.
func (s *Store) load(ctx context.Context) error {
	if s.timer == nil {
		s.timer = time.AfterFunc(idle, s.forget)
	}
	s.timer.Reset(idle)
	now := map[string]bool{}
	err := s.each(ctx, "SELECT id FROM document", nil, func(scan func(...any) error) error {
		var id string
		err := scan(&id)
		now[id] = true
		return err
	})
	if err != nil {
		return err
	}
	if s.words == nil {
		s.words = map[string]*words{}
	}
	for id := range s.words {
		if !now[id] {
			delete(s.words, id)
		}
	}
	for id := range now {
		if s.words[id] != nil {
			continue
		}
		var sealed [][]byte
		err := s.each(ctx, "SELECT text FROM document_passage WHERE document = ? ORDER BY number", []any{id}, func(scan func(...any) error) error {
			var text []byte
			err := scan(&text)
			sealed = append(sealed, text)
			return err
		})
		if err != nil {
			return err
		}
		all := make([]Part, len(sealed))
		for i, text := range sealed {
			if all[i], err = s.open(ctx, id, i+1, text); err != nil {
				if errors.Is(err, history.ErrLocked) || ctx.Err() != nil {
					return err
				}
				return fmt.Errorf("%w: %v", ErrDamaged, err)
			}
		}
		s.words[id] = wordsOf(all)
	}
	return nil
}

func (s *Store) forget() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.words, s.vectors = nil, nil
}
