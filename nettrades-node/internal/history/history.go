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
//	- On a computer of an organisation its rule counts for the conversations
//	  that began there (#644, rules.go): some can't be deleted, or leave the
//	  list and are removed later.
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

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/preset"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

const (
	// MaxTitle is how many characters of a title are kept.
	MaxTitle = 200
	// MaxMessages is how many messages one conversation can have.
	MaxMessages = 10_000
	// MaxFiles is how many files can go with one question.
	MaxFiles = 50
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

// ErrKept: the organisation doesn't let people delete this conversation.
var ErrKept = errors.New("your organisation keeps this conversation: it can't be deleted here")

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
	Files     []File    `json:"files,omitempty"` // that went with a question
	Sources   []Source  `json:"sources,omitempty"`
	Cited     bool      `json:"cited,omitempty"` // content has the numbers of the sources
	Tokens    int       `json:"tokens,omitempty"`
	PerSecond float64   `json:"per_second,omitempty"`
	At        time.Time `json:"at"`
}

// File is what went with a question (#296): the text of a file, or a picture
// (#933) as a data: address. It is kept with the question, because the model is
// sent the whole conversation each time.
type File struct {
	Name    string `json:"name"`
	Text    string `json:"text,omitempty"`
	Picture string `json:"picture,omitempty"`
}

// A picture is one that is in the text itself, and never the address of one
// somewhere else.
var pictureRE = regexp.MustCompile(`^data:image/(png|jpeg);base64,[A-Za-z0-9+/]+=*$`)

// Source is a passage of a document that an answer comes from (#647): where it
// is, and not what it says.
type Source struct {
	Number   int    `json:"number"`
	Document string `json:"document"`
	Name     string `json:"name"`
	Passage  int    `json:"passage"`
	Page     int    `json:"page,omitempty"`
	Heading  string `json:"heading,omitempty"`
}

// What deleting a conversation does now.
const (
	DeleteYes  = "yes"  // it is removed for good
	DeleteKept = "kept" // it leaves the list, and the organisation's rule keeps it for a time
	DeleteNo   = "no"   // the organisation doesn't allow it
)

// Conversation is one without its messages.
type Conversation struct {
	ID    string `json:"id"`
	Title string `json:"title"`
	// Own: it is the person's own, because it began while this computer
	// didn't belong to the organisation that it belongs to now.
	Own       bool      `json:"own"`
	Delete    string    `json:"delete"` // DeleteYes, DeleteKept or DeleteNo
	CreatedAt time.Time `json:"created_at"`
	ChangedAt time.Time `json:"changed_at"`
	// Instructions are what the model is told in it (#296): a copy of the saved
	// ones that the person chose. Only Get gives them.
	Instructions *preset.Instructions `json:"instructions,omitempty"`
}

// Key finds the key of the conversations. fits says whether a key is the one
// that is looked for; create: there is none yet, so a new one may be made.
type Key func(fits func(key string) bool, create bool) (string, error)

// Store holds the conversations of one NODE. It is safe for concurrent use.
type Store struct {
	db    *store.DB
	key   Key
	rules func() Rules
	now   func() time.Time

	mu     sync.Mutex
	cipher cipher.AEAD
}

// New uses db. rules says what counts now.
func New(db *store.DB, key Key, rules func() Rules) *Store {
	return &Store{db: db, key: key, rules: rules, now: time.Now}
}

var validID = regexp.MustCompile(`^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)

// Save writes the messages of a conversation from a place on, and removes
// what it had from there. From place 0 it makes the conversation when there is
// none; from a later place that is ErrNotFound, so an answer that arrives
// after its conversation was deleted doesn't bring it back. title "" leaves
// the title as it is.
func (s *Store) Save(ctx context.Context, id, title string, from int, messages []Message) (Conversation, error) {
	return s.SaveWith(ctx, id, title, from, messages, nil)
}

// SaveWith is Save, and keeps with the conversation what the model is told in
// it. nil: that stays as it is; empty: it is told nothing any more.
func (s *Store) SaveWith(ctx context.Context, id, title string, from int, messages []Message, told *preset.Instructions) (Conversation, error) {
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
		if len(m.Files) > 0 && m.Role != "user" || len(m.Files) > MaxFiles {
			return Conversation{}, InvalidError(fmt.Sprintf("files go with a question, %d at most", MaxFiles))
		}
		for _, f := range m.Files {
			if f.Picture != "" && !pictureRE.MatchString(f.Picture) {
				return Conversation{}, InvalidError("a picture is a PNG or a JPEG, in the message itself")
			}
		}
	}
	if told != nil && *told != (preset.Instructions{}) {
		clean, err := told.Clean()
		if err != nil {
			return Conversation{}, err
		}
		told = &clean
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
	rules := s.rules()
	c := Conversation{ID: id, ChangedAt: now}
	removed := false
	err = s.db.Do(ctx, func(tx *sql.Tx) error {
		var sealed []byte
		var organisation string
		var created, changed int64
		var hidden sql.NullInt64
		err := tx.QueryRowContext(ctx, "SELECT title, organisation, created_at, changed_at, hidden_at FROM conversation WHERE id = ?", id).
			Scan(&sealed, &organisation, &created, &changed, &hidden)
		switch {
		case hidden.Valid:
			return ErrNotFound
		case errors.Is(err, sql.ErrNoRows) && from > 0:
			return ErrNotFound
		case errors.Is(err, sql.ErrNoRows):
			if title == "" {
				title = "Conversation"
			}
			organisation, created = rules.Organisation, now.UnixMilli()
		case err != nil:
			return err
		case title == "":
			t, err := decrypt(seal, sealed, id, "title")
			if err != nil {
				return err
			}
			title = string(t)
		}
		c.Title, c.CreatedAt = title, time.UnixMilli(created).UTC()
		c.Own, c.Delete = !rules.theirs(organisation), rules.deleting(organisation)
		oldTitle := sealed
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
			if c.Delete != DeleteYes {
				if err := s.keepReplaced(ctx, tx, seal, id, oldTitle, organisation, created, changed, from, messages); err != nil {
					return err
				}
			}
			removed = true
			if _, err := tx.ExecContext(ctx, "DELETE FROM message WHERE conversation_id = ? AND place >= ?", id, from); err != nil {
				return err
			}
		}
		// After that, so what was replaced is kept with the ones it had.
		if told != nil {
			if err := tell(ctx, tx, seal, id, *told); err != nil {
				return err
			}
		}
		return write(ctx, tx, seal, id, from, messages)
	})
	if err == nil && removed {
		err = s.db.Settle(ctx)
	}
	return c, err
}

// write adds messages from a place on.
func write(ctx context.Context, tx *sql.Tx, seal cipher.AEAD, id string, from int, messages []Message) error {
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
}

// instructionsPlace is where the instructions of a conversation are encrypted for.
const instructionsPlace = "instructions"

// tell sets what the model is told in a conversation. Empty: nothing.
func tell(ctx context.Context, tx *sql.Tx, seal cipher.AEAD, id string, i preset.Instructions) error {
	var sealed []byte
	if i != (preset.Instructions{}) {
		text, err := json.Marshal(i)
		if err != nil {
			return err
		}
		if sealed, err = encrypt(seal, text, id, instructionsPlace); err != nil {
			return err
		}
	}
	_, err := tx.ExecContext(ctx, "UPDATE conversation SET instructions = ? WHERE id = ?", sealed, id)
	return err
}

// toldIn gives what the model is told in a conversation; nil: nothing.
func toldIn(ctx context.Context, tx *sql.Tx, seal cipher.AEAD, id string) (*preset.Instructions, error) {
	var sealed []byte
	if err := tx.QueryRowContext(ctx, "SELECT instructions FROM conversation WHERE id = ?", id).Scan(&sealed); err != nil || sealed == nil {
		return nil, err
	}
	text, err := decrypt(seal, sealed, id, instructionsPlace)
	if err != nil {
		return nil, err
	}
	var i preset.Instructions
	return &i, json.Unmarshal(text, &i)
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
		" WHERE hidden_at IS NULL AND (changed_at, id) < (?, ?) ORDER BY changed_at DESC, id DESC LIMIT ?", at, id, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	rules := s.rules()
	out := []Conversation{}
	for rows.Next() {
		c, err := read(rows, seal, rules)
		if err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	return out, rows.Err()
}

func read(row interface{ Scan(...any) error }, seal cipher.AEAD, rules Rules) (Conversation, error) {
	var c Conversation
	var sealed []byte
	var organisation string
	var created, changed int64
	if err := row.Scan(&c.ID, &sealed, &organisation, &created, &changed); err != nil {
		return c, err
	}
	title, err := decrypt(seal, sealed, c.ID, "title")
	c.Title, c.Own, c.Delete = string(title), !rules.theirs(organisation), rules.deleting(organisation)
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
		c, err = read(tx.QueryRowContext(ctx, "SELECT id, title, organisation, created_at, changed_at FROM conversation WHERE id = ? AND hidden_at IS NULL", id), seal, s.rules())
		if errors.Is(err, sql.ErrNoRows) {
			return ErrNotFound
		}
		if err != nil {
			return err
		}
		if c.Instructions, err = toldIn(ctx, tx, seal, id); err != nil {
			return err
		}
		messages, err = messagesOf(ctx, tx, seal, id, 0)
		return err
	})
	return c, messages, err
}

// messagesOf gives the messages of a conversation from a place on.
func messagesOf(ctx context.Context, tx *sql.Tx, seal cipher.AEAD, id string, from int) ([]Message, error) {
	rows, err := tx.QueryContext(ctx, "SELECT place, body FROM message WHERE conversation_id = ? AND place >= ? ORDER BY place", id, from)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Message{}
	for rows.Next() {
		var place int
		var body []byte
		if err := rows.Scan(&place, &body); err != nil {
			return nil, err
		}
		if body, err = decrypt(seal, body, id, fmt.Sprint(place)); err != nil {
			return nil, err
		}
		var m Message
		if err := json.Unmarshal(body, &m); err != nil {
			return nil, err
		}
		out = append(out, m)
	}
	return out, rows.Err()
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
	seal, err := sealer(key)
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

func sealer(key string) (cipher.AEAD, error) {
	raw, err := hex.DecodeString(key)
	if err != nil || len(raw) != 32 {
		return nil, ErrLocked
	}
	block, err := aes.NewCipher(raw)
	if err != nil {
		return nil, err
	}
	return cipher.NewGCM(block)
}

// again finds the key when no conversation has it any more (DeleteAll) but
// something of another part of the NODE has. It is the one that opens that.
func (s *Store) again(ctx context.Context, sealed []byte, place string) ([]byte, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var seal cipher.AEAD
	var text []byte
	key, err := s.key(func(k string) bool {
		var err error
		if seal, err = sealer(k); err == nil {
			text, err = decrypt(seal, sealed, "other", place)
		}
		return err == nil
	}, false)
	if err != nil {
		return nil, fmt.Errorf("%w (%v)", ErrLocked, err)
	}
	if err := s.db.Do(ctx, func(tx *sql.Tx) error { return store.SetNote(ctx, tx, keyNote, fingerprint(key)) }); err != nil {
		return nil, err
	}
	s.cipher = seal
	return text, nil
}

// fingerprint tells keys apart, and says nothing about the key.
func fingerprint(key string) string {
	sum := sha256.Sum256([]byte("nettrades conversation key " + key))
	return hex.EncodeToString(sum[:8])
}

// Seal encrypts a text of another part of the NODE with the same key, for a
// place that begins with the name of that part.
func (s *Store) Seal(ctx context.Context, text []byte, place string) ([]byte, error) {
	seal, err := s.unlocked(ctx, true)
	if err != nil {
		return nil, err
	}
	return encrypt(seal, text, "other", place)
}

// Open gives back what Seal encrypted for this place.
func (s *Store) Open(ctx context.Context, sealed []byte, place string) ([]byte, error) {
	seal, err := s.unlocked(ctx, false)
	if err != nil {
		return nil, err
	}
	if seal == nil {
		return s.again(ctx, sealed, place)
	}
	return decrypt(seal, sealed, "other", place)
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
