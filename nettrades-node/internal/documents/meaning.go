// =============================================================================
// FILE: nettrades-node/internal/documents/meaning.go
// PURPOSE:
//
//	Finds passages by what they mean (#647), beside their words: a question in
//	other words, or in another language than the document. It needs a model
//	(internal/embedder) that the person gets when they want it. Without it,
//	and until a passage has its vector, the words alone find it.
//
//	Learn gives every passage its vector, in the background and a few at a
//	time, so it goes on after a restart where it was. The vectors say what a
//	text is about, so they are encrypted as the text is.
//
//	The question is compared with every vector. For as many passages as a
//	NODE can hold that takes some milliseconds, and it finds the best for sure.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package documents

import (
	"cmp"
	"context"
	"database/sql"
	"encoding/binary"
	"errors"
	"fmt"
	"math"
	"slices"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
)

const (
	each = 50 // how many the words and the vectors give
	// How the two lists are put together: a place n gives weight / (rankFrom + n).
	// Measured for the Coordinator (docs/developer/documents.md).
	rankFrom, byWords, byMeaning = 10, 1, 2

	batch        = 8 // passages between two commits
	questionTime = 15 * time.Second
	learnAgain   = time.Minute // after something went wrong
)

// Meaning turns texts into vectors of the length 1.
type Meaning interface {
	Ready() bool
	Passages(ctx context.Context, headings, texts []string) ([][]float32, error)
	Question(ctx context.Context, question string) ([]float32, error)
}

func vectorPlace(id string, n int) string { return textPlace(id, n) + "/vector" }

// Wake makes Learn look again: a document or the model has come.
func (s *Store) Wake() {
	select {
	case s.wake <- struct{}{}:
	default: // one that waits is enough
	}
}

// Learn gives passages their vectors until ctx ends.
func (s *Store) Learn(ctx context.Context, logf func(string, ...any)) {
	again := time.NewTicker(learnAgain)
	defer again.Stop()
	said := ""
	for {
		for more := s.Meaning != nil && s.Meaning.Ready(); more && !(s.Paused != nil && s.Paused()) && ctx.Err() == nil; {
			var err error
			if more, err = s.learn(ctx); err != nil {
				if ctx.Err() == nil && err.Error() != said { // once, and not every minute
					said = err.Error()
					logf("documents: not all of them can be found by meaning yet: %v", err)
				}
				break
			}
			said = ""
		}
		select {
		case <-ctx.Done():
			return
		case <-s.wake:
		case <-again.C:
		}
	}
}

// learn does one batch; false: there is none left.
func (s *Store) learn(ctx context.Context) (bool, error) {
	type place struct {
		id     string
		number int
		sealed []byte
	}
	var next []place
	err := s.db.Do(ctx, func(tx *sql.Tx) error {
		// A document's passages are learned in their order, so the last vector
		// says where to go on, however many there are.
		rows, err := tx.QueryContext(ctx, `SELECT p.document, p.number, p.text FROM (
				SELECT id, added_at, passages, coalesce((SELECT max(number) FROM document_vector WHERE document = id), 0) AS learned
				FROM document WHERE learned < passages ORDER BY added_at DESC, id LIMIT ?1) d
			JOIN document_passage p ON p.document = d.id AND p.number > d.learned AND p.number <= d.learned + ?1
			ORDER BY d.added_at DESC, d.id, p.number LIMIT ?1`, batch)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var p place
			if err := rows.Scan(&p.id, &p.number, &p.sealed); err != nil {
				return err
			}
			next = append(next, p)
		}
		return rows.Err()
	})
	if err != nil || len(next) == 0 {
		return false, err
	}
	headings, texts := make([]string, len(next)), make([]string, len(next))
	for i, p := range next {
		part, err := s.open(ctx, p.id, p.number, p.sealed)
		if errors.Is(err, history.ErrLocked) || ctx.Err() != nil {
			return false, err
		}
		if err != nil {
			return false, fmt.Errorf("%w: %w", ErrDamaged, err)
		}
		headings[i], texts[i] = part.Heading, part.Text
	}
	vectors, err := s.Meaning.Passages(ctx, headings, texts)
	if err != nil {
		return false, err
	}
	sealed := make([][]byte, len(next))
	for i, v := range vectors {
		b := make([]byte, 0, 4*len(v))
		for _, x := range v {
			b = binary.LittleEndian.AppendUint32(b, math.Float32bits(x))
		}
		if sealed[i], err = s.vault.Seal(ctx, b, vectorPlace(next[i].id, next[i].number)); err != nil {
			return false, err
		}
	}
	return true, s.db.Do(ctx, func(tx *sql.Tx) error {
		for i, p := range next {
			// Not for a document that was removed in the meantime.
			if _, err := tx.ExecContext(ctx, "INSERT INTO document_vector (document, number, vector) SELECT id, ?, ? FROM document WHERE id = ?", p.number, sealed[i], p.id); err != nil {
				return err
			}
		}
		return nil
	})
}

// Waiting is how many passages have no vector yet.
func (s *Store) Waiting(ctx context.Context) (n int, err error) {
	err = s.db.Do(ctx, func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx, "SELECT (SELECT coalesce(sum(passages), 0) FROM document) - (SELECT count(*) FROM document_vector)").Scan(&n)
	})
	return n, err
}

// Forget deletes every vector, after the person removed the model.
func (s *Store) Forget(ctx context.Context) error {
	err := s.db.Do(ctx, func(tx *sql.Tx) error {
		_, err := tx.ExecContext(ctx, "DELETE FROM document_vector")
		return err
	})
	if err != nil {
		return err
	}
	s.mu.Lock()
	s.vectors = nil
	s.mu.Unlock()
	return s.db.Settle(ctx)
}

// nearest are the passages that mean most what the question does.
func (s *Store) nearest(ctx context.Context, question []float32) ([]hit, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.loadVectors(ctx); err != nil {
		return nil, err
	}
	var best []hit // the best comes first
	for id, all := range s.vectors {
		for i, v := range all {
			sum := float32(0)
			for k, x := range question {
				sum += x * v[k]
			}
			h := hit{id, i + 1, float64(sum)}
			if len(best) == each && !before(h, best[each-1]) {
				continue
			}
			at, _ := slices.BinarySearchFunc(best, h, order)
			if len(best) == each {
				best = best[:each-1]
			}
			best = slices.Insert(best, at, h)
		}
	}
	return best, nil
}

func order(a, b hit) int {
	return cmp.Or(cmp.Compare(b.score, a.score), cmp.Compare(a.document, b.document), cmp.Compare(a.number, b.number))
}

func before(a, b hit) bool { return order(a, b) < 0 }

// loadVectors brings the vectors in the memory to what is in the database now.
// They come in the order of the passages, so the first n of a document are
// there.
func (s *Store) loadVectors(ctx context.Context) error {
	now := map[string]int{}
	err := s.each(ctx, "SELECT document, count(*) FROM document_vector GROUP BY document", nil, func(scan func(...any) error) error {
		var id string
		var n int
		err := scan(&id, &n)
		now[id] = n
		return err
	})
	if err != nil {
		return err
	}
	if s.vectors == nil {
		s.vectors = map[string][][]float32{}
	}
	for id := range s.vectors {
		if now[id] == 0 {
			delete(s.vectors, id)
		}
	}
	for id, n := range now {
		have := len(s.vectors[id])
		if have == n {
			continue
		}
		var sealed [][]byte
		err := s.each(ctx, "SELECT vector FROM document_vector WHERE document = ? AND number > ? ORDER BY number", []any{id, have}, func(scan func(...any) error) error {
			var b []byte
			err := scan(&b)
			sealed = append(sealed, b)
			return err
		})
		if err != nil {
			return err
		}
		more := make([][]float32, len(sealed))
		for i, b := range sealed {
			if b, err = s.vault.Open(ctx, b, vectorPlace(id, have+i+1)); err != nil {
				return err
			}
			v := make([]float32, len(b)/4)
			for k := range v {
				v[k] = math.Float32frombits(binary.LittleEndian.Uint32(b[4*k:]))
			}
			more[i] = v
		}
		s.vectors[id] = append(s.vectors[id], more...)
	}
	return nil
}

// each reads rows.
func (s *Store) each(ctx context.Context, query string, args []any, row func(scan func(...any) error) error) error {
	return s.db.Do(ctx, func(tx *sql.Tx) error {
		rows, err := tx.QueryContext(ctx, query, args...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			if err := row(rows.Scan); err != nil {
				return err
			}
		}
		return rows.Err()
	})
}

// together makes one list of two, each with its best first.
func together(said, meant []hit) []hit {
	type place struct {
		document string
		number   int
	}
	scores := map[place]float64{}
	for _, l := range []struct {
		weight float64
		found  []hit
	}{{byWords, said}, {byMeaning, meant}} {
		for i, h := range l.found[:min(len(l.found), each)] {
			scores[place{h.document, h.number}] += l.weight / float64(rankFrom+i)
		}
	}
	out := make([]hit, 0, len(scores))
	for p, score := range scores {
		out = append(out, hit{p.document, p.number, score})
	}
	slices.SortFunc(out, order)
	return out
}
