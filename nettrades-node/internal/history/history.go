// =============================================================================
// FILE: nettrades-node/internal/history/history.go
// PURPOSE:
//
//	The conversations that a person has with the models on this computer
//	(#9). They stay here: nothing sends them anywhere.
//
//	- Titles and messages are encrypted (AES-256-GCM). The key is in the
//	  keychain of the operating system, not in the database, so a copy of
//	  the data directory alone doesn't show them. Each text is bound to its
//	  conversation and place, so none can be moved to another.
//	- The key is made with the first conversation. When the keychain doesn't
//	  give it later, the answer is ErrLocked, never an empty list and never
//	  a new key: the next request asks the keychain again. Deleting
//	  everything works without the key.
//	- Deleting is real: the text is overwritten in the database file, and
//	  the log is emptied before the caller is told that it is done.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package history

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

const (
	// MaxTitle is how many characters of a title are kept.
	MaxTitle = 200
	// MaxMessages is how many messages one conversation can have.
	MaxMessages = 10_000
	// MaxPage is how many conversations List gives at most.
	MaxPage = 200

	keyNote = "conversation-key" // the note with the key's fingerprint
)

var (
	// ErrLocked: the key isn't available now.
	ErrLocked = errors.New("the key of the saved conversations can't be read from this computer's keychain. " +
		"Unlock the keychain or sign in again. If the key is lost, delete all saved conversations to start again")
	// ErrNotFound: there is no such conversation, or not any more.
	ErrNotFound = errors.New("there is no such conversation")
	// ErrPlace: the messages would leave a gap.
	ErrPlace = errors.New("this conversation has changed: load it again")
)

// InvalidError says what is wrong with what was sent.
type InvalidError string

func (e InvalidError) Error() string { return string(e) }

// Message is one message, as the chat shows it.
type Message struct {
	Role      string    `json:"role"` // user or assistant
	Content   string    `json:"content"`
	Reasoning string    `json:"reasoning,omitempty"`
	Model     string    `json:"model,omitempty"` // who wrote an answer
	Note      string    `json:"note,omitempty"`  // such as "Stopped"
	Error     bool      `json:"error,omitempty"` // content says what went wrong
	Tokens    int       `json:"tokens,omitempty"`
	PerSecond float64   `json:"per_second,omitempty"`
	At        time.Time `json:"at"`
}

// Conversation is one without its messages.
type Conversation struct {
	ID    string `json:"id"`
	Title string `json:"title"`
	// Own: it began while this computer belonged to no organisation.
	Own       bool      `json:"own"`
	CreatedAt time.Time `json:"created_at"`
	ChangedAt time.Time `json:"changed_at"`
}

// Key finds the key of the conversations. fits says whether a key is the one
// that is looked for; create: there is none yet, so a new one may be made.
type Key func(fits func(key string) bool, create bool) (string, error)

// Store holds the conversations of one NODE. It is safe for concurrent use.
type Store struct {
	db           *store.DB
	key          Key
	organisation func() string
	now          func() time.Time

	mu     sync.Mutex
	cipher cipher.AEAD
}

// New uses db. organisation names the one that this computer belongs to, ""
// for none.
func New(db *store.DB, key Key, organisation func() string) *Store {
	return &Store{db: db, key: key, organisation: organisation, now: time.Now}
}

var validID = regexp.MustCompile(`^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)

// Save writes the messages of a conversation from a place on, and removes
// what it had from there. From place 0 it makes the conversation when there is
// none; from a later place that is ErrNotFound, so an answer that arrives
// after its conversation was deleted doesn't bring it back. title "" leaves
// the title as it is.
func (s *Store) Save(ctx context.Context, id, title string, from int, messages []Message) (Conversation, error) {
	if !validID.MatchString(id) {
		return Conversation{}, InvalidError("a conversation needs a UUID as its id")
	}
	if from < 0 || from+len(messages) > MaxMessages {
		return Conversation{}, InvalidError(fmt.Sprintf("a conversation has at most %d messages", MaxMessages))
	}
	if from == 0 && len(messages) == 0 {
		return Conversation{}, InvalidError("a conversation needs a message")
	}
	for _, m := range messages {
		if m.Role != "user" && m.Role != "assistant" {
			return Conversation{}, InvalidError("the role of a message is user or assistant")
		}
	}
	title = strings.Join(strings.Fields(title), " ")
	if r := []rune(title); len(r) > MaxTitle {
		title = string(r[:MaxTitle])
	}
	seal, err := s.unlocked(ctx, true)
	if err != nil {
		return Conversation{}, err
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	c := Conversation{ID: id, ChangedAt: now}
	removed := false
	err = s.db.Do(ctx, func(tx *sql.Tx) error {
		var sealed []byte
		var organisation string
		var created int64
		err := tx.QueryRowContext(ctx, "SELECT title, organisation, created_at FROM conversation WHERE id = ?", id).
			Scan(&sealed, &organisation, &created)
		switch {
		case errors.Is(err, sql.ErrNoRows) && from > 0:
			return ErrNotFound
		case errors.Is(err, sql.ErrNoRows):
			if title == "" {
				title = "Conversation"
			}
			organisation, created = s.organisation(), now.UnixMilli()
		case err != nil:
			return err
		case title == "":
			t, err := decrypt(seal, sealed, id, "title")
			if err != nil {
				return err
			}
			title = string(t)
		}
		c.Title, c.Own, c.CreatedAt = title, organisation == "", time.UnixMilli(created).UTC()
		if sealed, err = encrypt(seal, []byte(title), id, "title"); err != nil {
			return err
		}
		if _, err := tx.ExecContext(ctx, "INSERT INTO conversation (id, title, organisation, created_at, changed_at)"+
			" VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET title = excluded.title, changed_at = excluded.changed_at",
			id, sealed, organisation, created, now.UnixMilli()); err != nil {
			return err
		}
		var count int
		if err := tx.QueryRowContext(ctx, "SELECT count(*) FROM message WHERE conversation_id = ?", id).Scan(&count); err != nil {
			return err
		}
		if from > count {
			return ErrPlace
		}
		if count > from {
			removed = true
			if _, err := tx.ExecContext(ctx, "DELETE FROM message WHERE conversation_id = ? AND place >= ?", id, from); err != nil {
				return err
			}
		}
		for i, m := range messages {
			body, err := json.Marshal(m)
			if err != nil {
				return err
			}
			if body, err = encrypt(seal, body, id, fmt.Sprint(from+i)); err != nil {
				return err
			}
			if _, err := tx.ExecContext(ctx, "INSERT INTO message (conversation_id, place, body) VALUES (?, ?, ?)", id, from+i, body); err != nil {
				return err
			}
		}
		return nil
	})
	if err == nil && removed {
		err = s.db.Settle(ctx)
	}
	return c, err
}

// List gives the conversations, the last changed first. before is the last one
// of the page before, nil for the first page.
func (s *Store) List(ctx context.Context, before *Conversation, limit int) ([]Conversation, error) {
	if limit < 1 || limit > MaxPage {
		limit = MaxPage
	}
	seal, err := s.unlocked(ctx, false)
	if err != nil {
		return nil, err
	}
	at, id := int64(1)<<62, ""
	if before != nil {
		at, id = before.ChangedAt.UnixMilli(), before.ID
	}
	rows, err := s.db.QueryContext(ctx, "SELECT id, title, organisation, created_at, changed_at FROM conversation"+
		" WHERE (changed_at, id) < (?, ?) ORDER BY changed_at DESC, id DESC LIMIT ?", at, id, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Conversation{}
	for rows.Next() {
		c, err := read(rows, seal)
		if err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	return out, rows.Err()
}

func read(row interface{ Scan(...any) error }, seal cipher.AEAD) (Conversation, error) {
	var c Conversation
	var sealed []byte
	var organisation string
	var created, changed int64
	if err := row.Scan(&c.ID, &sealed, &organisation, &created, &changed); err != nil {
		return c, err
	}
	title, err := decrypt(seal, sealed, c.ID, "title")
	c.Title, c.Own = string(title), organisation == ""
	c.CreatedAt, c.ChangedAt = time.UnixMilli(created).UTC(), time.UnixMilli(changed).UTC()
	return c, err
}

// Get gives one conversation with its messages.
func (s *Store) Get(ctx context.Context, id string) (Conversation, []Message, error) {
	seal, err := s.unlocked(ctx, false)
	if err != nil {
		return Conversation{}, nil, err
	}
	var c Conversation
	messages := []Message{}
	err = s.db.Do(ctx, func(tx *sql.Tx) error {
		c, err = read(tx.QueryRowContext(ctx, "SELECT id, title, organisation, created_at, changed_at FROM conversation WHERE id = ?", id), seal)
		if errors.Is(err, sql.ErrNoRows) {
			return ErrNotFound
		}
		if err != nil {
			return err
		}
		rows, err := tx.QueryContext(ctx, "SELECT place, body FROM message WHERE conversation_id = ? ORDER BY place", id)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var place int
			var body []byte
			if err := rows.Scan(&place, &body); err != nil {
				return err
			}
			if body, err = decrypt(seal, body, id, fmt.Sprint(place)); err != nil {
				return err
			}
			var m Message
			if err := json.Unmarshal(body, &m); err != nil {
				return err
			}
			messages = append(messages, m)
		}
		return rows.Err()
	})
	return c, messages, err
}

// Delete removes one conversation, for good.
func (s *Store) Delete(ctx context.Context, id string) error {
	r, err := s.db.ExecContext(ctx, "DELETE FROM conversation WHERE id = ?", id)
	if err != nil {
		return err
	}
	if n, err := r.RowsAffected(); err != nil || n == 0 {
		return errors.Join(ErrNotFound, err)
	}
	return s.db.Settle(ctx)
}

// DeleteAll removes every conversation, for good, and says how many. It needs
// no key; the next conversation finds or makes one.
func (s *Store) DeleteAll(ctx context.Context) (int64, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var n int64
	err := s.db.Do(ctx, func(tx *sql.Tx) error {
		r, err := tx.ExecContext(ctx, "DELETE FROM conversation")
		if err != nil {
			return err
		}
		if n, err = r.RowsAffected(); err != nil {
			return err
		}
		if s.cipher != nil {
			return nil // the key is here, and stays the one
		}
		return store.SetNote(ctx, tx, keyNote, "")
	})
	if err != nil {
		return 0, err
	}
	return n, s.db.Settle(ctx)
}

// unlocked gives what encrypts and decrypts, with the key from the keychain.
// create: a conversation is being saved, so the first key may be made. Without a
// key and without conversations it gives nil: there is nothing to decrypt.
func (s *Store) unlocked(ctx context.Context, create bool) (cipher.AEAD, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.cipher != nil {
		return s.cipher, nil
	}
	var known string
	err := s.db.Do(ctx, func(tx *sql.Tx) (err error) {
		known, err = store.Note(ctx, tx, keyNote)
		return err
	})
	if err != nil {
		return nil, err
	}
	if known == "" && !create {
		return nil, nil
	}
	key, err := s.key(func(k string) bool { return known == "" || fingerprint(k) == known }, known == "")
	if err != nil {
		return nil, fmt.Errorf("%w (%v)", ErrLocked, err)
	}
	raw, err := hex.DecodeString(key)
	if err != nil || len(raw) != 32 {
		return nil, ErrLocked
	}
	block, err := aes.NewCipher(raw)
	if err != nil {
		return nil, err
	}
	seal, err := cipher.NewGCM(block)
	if err != nil {
		return nil, err
	}
	if known == "" {
		// Before the first text is written: a key that isn't known would be
		// replaced one day, and the text lost.
		err := s.db.Do(ctx, func(tx *sql.Tx) error { return store.SetNote(ctx, tx, keyNote, fingerprint(key)) })
		if err != nil {
			return nil, err
		}
	}
	s.cipher = seal
	return seal, nil
}

// fingerprint tells keys apart, and says nothing about the key.
func fingerprint(key string) string {
	sum := sha256.Sum256([]byte("nettrades conversation key " + key))
	return hex.EncodeToString(sum[:8])
}

// encrypt seals a text for one place in one conversation.
func encrypt(seal cipher.AEAD, text []byte, id, place string) ([]byte, error) {
	nonce := make([]byte, seal.NonceSize(), seal.NonceSize()+len(text)+seal.Overhead())
	if _, err := rand.Read(nonce); err != nil {
		return nil, err
	}
	return seal.Seal(nonce, nonce, text, []byte(id+"/"+place)), nil
}

func decrypt(seal cipher.AEAD, sealed []byte, id, place string) ([]byte, error) {
	if seal == nil || len(sealed) < seal.NonceSize() {
		return nil, errors.New("a saved conversation can't be read")
	}
	n := seal.NonceSize()
	text, err := seal.Open(nil, sealed[:n], sealed[n:], []byte(id+"/"+place))
	if err != nil {
		return nil, fmt.Errorf("a saved conversation can't be read: %w", err)
	}
	return text, nil
}
