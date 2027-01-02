// =============================================================================
// FILE: nettrades-node/internal/history/rules.go
// PURPOSE:
//
//	Deleting saved conversations: by the person, and by itself after a time
//	(#644). On a computer of an organisation, its rule counts for the
//	conversations that began while the computer belonged to it. All others
//	are the person's own, also those from another organisation.
//
//	A conversation that its person deletes while the rule keeps it is hidden:
//	it is in no list, can't be opened, and Tidy removes it when its time has
//	come. An earlier message that is changed in such a conversation leaves a
//	hidden copy of the conversation as it was.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package history

import (
	"context"
	"crypto/cipher"
	"crypto/rand"
	"database/sql"
	"errors"
	"fmt"
	"reflect"
	"strconv"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

// Rules is what counts now.
type Rules struct {
	Organisation string          // the one this computer belongs to, "" for none
	Rule         policy.ChatRule // the organisation's rule
	// DeleteDays: conversations are deleted so long after the last message, as
	// the person chose; 0: never. For those of the organisation only when
	// Everywhere.
	DeleteDays int
	Everywhere bool
}

// theirs: a conversation that began there belongs to the organisation.
func (r Rules) theirs(organisation string) bool {
	return organisation != "" && organisation == r.Organisation
}

// removal says when conversations are removed, in days after the last message, or
// never (ever false).
func (r Rules) removal(theirs, hidden bool) (days int, ever bool) {
	if !theirs {
		return r.DeleteDays, hidden || r.DeleteDays > 0
	}
	if !hidden && r.Everywhere && r.DeleteDays > 0 {
		return r.DeleteDays, true
	}
	return r.Rule.Removal(hidden)
}

// deleting says what happens when the person deletes a conversation now.
func (r Rules) deleting(organisation string) string {
	if !r.theirs(organisation) {
		return DeleteYes
	}
	if r.Rule.PeopleDelete == policy.PeopleDeleteNo {
		return DeleteNo
	}
	if days, ever := r.Rule.Removal(true); r.Rule.PeopleDelete == policy.PeopleDeleteYes && ever && days == 0 {
		return DeleteYes
	}
	return DeleteKept
}

// Delete deletes one conversation. kept: it has left the list, and the
// organisation's rule keeps it for a time.
func (s *Store) Delete(ctx context.Context, id string) (kept bool, err error) {
	rules := s.rules()
	err = s.db.Do(ctx, func(tx *sql.Tx) error {
		var organisation string
		err := tx.QueryRowContext(ctx, "SELECT organisation FROM conversation WHERE id = ? AND hidden_at IS NULL", id).Scan(&organisation)
		if errors.Is(err, sql.ErrNoRows) {
			return ErrNotFound
		}
		if err != nil {
			return err
		}
		switch rules.deleting(organisation) {
		case DeleteNo:
			return ErrKept
		case DeleteKept:
			kept = true
			_, err = tx.ExecContext(ctx, "UPDATE conversation SET hidden_at = ? WHERE id = ?", s.now().UnixMilli(), id)
		default:
			_, err = tx.ExecContext(ctx, "DELETE FROM conversation WHERE id = ?", id)
		}
		return err
	})
	if err != nil || kept {
		return kept, err
	}
	return false, s.db.Settle(ctx)
}

// Deleted says what became of the conversations.
type Deleted struct {
	Deleted int64 `json:"deleted"` // removed for good
	Kept    int64 `json:"kept"`    // off the list, kept for a time
	Refused int64 `json:"refused"` // still in the list
}

// DeleteAll deletes every conversation, as Delete does. It needs no key; when
// none is left, the next conversation finds or makes one.
func (s *Store) DeleteAll(ctx context.Context) (Deleted, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	rules := s.rules()
	var d Deleted
	err := s.db.Do(ctx, func(tx *sql.Tx) (err error) {
		change := func(query string, args ...any) int64 {
			if err != nil {
				return 0
			}
			var r sql.Result
			if r, err = tx.ExecContext(ctx, query, args...); err != nil {
				return 0
			}
			n, _ := r.RowsAffected()
			return n
		}
		// What was hidden and belongs to no rule any more goes too.
		change("DELETE FROM conversation WHERE hidden_at IS NOT NULL AND NOT (organisation <> '' AND organisation = ?)", rules.Organisation)
		d.Deleted = change("DELETE FROM conversation WHERE hidden_at IS NULL AND NOT (organisation <> '' AND organisation = ?)", rules.Organisation)
		const theirs = " WHERE hidden_at IS NULL AND organisation <> '' AND organisation = ?"
		switch rules.deleting(rules.Organisation) {
		case DeleteYes:
			d.Deleted += change("DELETE FROM conversation"+theirs, rules.Organisation)
		case DeleteKept:
			d.Kept = change("UPDATE conversation SET hidden_at = ?"+theirs, s.now().UnixMilli(), rules.Organisation)
		case DeleteNo:
			if err == nil {
				err = tx.QueryRowContext(ctx, "SELECT count(*) FROM conversation"+theirs, rules.Organisation).Scan(&d.Refused)
			}
		}
		if err != nil || s.cipher != nil {
			return err // with the key here, it stays the one
		}
		var left int
		if err := tx.QueryRowContext(ctx, "SELECT count(*) FROM conversation").Scan(&left); err != nil || left > 0 {
			return err
		}
		return store.SetNote(ctx, tx, keyNote, "")
	})
	if err != nil {
		return Deleted{}, err
	}
	return d, s.db.Settle(ctx)
}

const (
	day = 24 * time.Hour
	// After so long without a look, or with a clock that went back, nothing is
	// removed for settleTime: the computer was off for long, or its clock
	// is wrong. A wrong clock must not cost anybody their conversations.
	longAway   = 30 * day
	settleTime = day

	tidyNote = "conversations-tidied" // when Tidy looked last, and from when it may remove
)

// Tidy removes the conversations whose time has come, for good, and says how
// many. It needs no key.
func (s *Store) Tidy(ctx context.Context) (int64, error) {
	rules, now := s.rules(), s.now()
	var n int64
	err := s.db.Do(ctx, func(tx *sql.Tx) error {
		wait, err := s.clockSettles(ctx, tx, now)
		if err != nil || wait {
			return err
		}
		for _, theirs := range []bool{false, true} {
			for _, hidden := range []bool{false, true} {
				days, ever := rules.removal(theirs, hidden)
				if !ever {
					continue
				}
				query := "DELETE FROM conversation WHERE changed_at <= ? AND (hidden_at IS NOT NULL) = ? AND (organisation <> '' AND organisation = ?) = ?"
				before := now.Add(-time.Duration(days) * day).UnixMilli()
				if hidden && !theirs {
					before = 1 << 62 // deleted by the person, and nothing keeps it any more
				}
				r, err := tx.ExecContext(ctx, query, before, hidden, rules.Organisation, theirs)
				if err != nil {
					return err
				}
				some, err := r.RowsAffected()
				if err != nil {
					return err
				}
				n += some
			}
		}
		return nil
	})
	if err != nil || n == 0 {
		return 0, err
	}
	return n, s.db.Settle(ctx)
}

// clockSettles notes the time, and says whether to wait.
func (s *Store) clockSettles(ctx context.Context, tx *sql.Tx, now time.Time) (bool, error) {
	note, err := store.Note(ctx, tx, tidyNote)
	if err != nil {
		return false, err
	}
	var last, from int64
	if _, err := fmt.Sscan(note, &last, &from); err != nil {
		last, from = now.Unix(), 0 // the first look
	}
	if away := now.Sub(time.Unix(last, 0)); away > longAway || away < -time.Hour {
		from = now.Add(settleTime).Unix()
	}
	if from > now.Add(settleTime).Unix() {
		from = 0 // noted by a clock that was ahead
	}
	err = store.SetNote(ctx, tx, tidyNote, strconv.FormatInt(now.Unix(), 10)+" "+strconv.FormatInt(from, 10))
	return now.Unix() < from, err
}

// keepReplaced keeps a hidden copy of a conversation of the organisation before
// messages take the place of what it says from a place on. Messages that say
// the same, only more, replace nothing.
func (s *Store) keepReplaced(ctx context.Context, tx *sql.Tx, seal cipher.AEAD, id string, title []byte,
	organisation string, created, changed int64, from int, messages []Message) error {
	old, err := messagesOf(ctx, tx, seal, id, 0)
	if err != nil {
		return err
	}
	tail := old[from:]
	if len(tail) <= len(messages) {
		same := true
		for i, m := range tail {
			n := messages[i]
			same = same && m.At.Equal(n.At)
			m.At, n.At = time.Time{}, time.Time{}
			same = same && reflect.DeepEqual(m, n)
		}
		if same {
			return nil
		}
	}
	name, err := decrypt(seal, title, id, "title")
	if err != nil {
		return err
	}
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		return err
	}
	b[6], b[8] = b[6]&0x0f|0x40, b[8]&0x3f|0x80
	copied := fmt.Sprintf("%x-%x-%x-%x-%x", b[:4], b[4:6], b[6:8], b[8:10], b[10:])
	sealed, err := encrypt(seal, name, copied, "title")
	if err != nil {
		return err
	}
	if _, err := tx.ExecContext(ctx, "INSERT INTO conversation (id, title, organisation, created_at, changed_at, hidden_at)"+
		" VALUES (?, ?, ?, ?, ?, ?)", copied, sealed, organisation, created, changed, s.now().UnixMilli()); err != nil {
		return err
	}
	told, err := toldIn(ctx, tx, seal, id)
	if err != nil {
		return err
	}
	if told != nil {
		if err := tell(ctx, tx, seal, copied, *told); err != nil {
			return err
		}
	}
	return write(ctx, tx, seal, copied, 0, old)
}
