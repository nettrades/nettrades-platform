package history

import (
	"bytes"
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/preset"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/secrets"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

var ctx = context.Background()

// setup is a NODE with its data directory and its keychain.
type setup struct {
	*Store
	t        *testing.T
	dir      string
	db       *store.DB
	keychain secrets.FileStore
	what     Rules
	clock    time.Time
}

func start(t *testing.T) *setup {
	s := &setup{t: t, dir: t.TempDir(), keychain: secrets.FileStore{Path: filepath.Join(t.TempDir(), "key")},
		clock: time.Date(2026, 12, 26, 9, 0, 0, 0, time.UTC)}
	s.restart()
	t.Cleanup(func() { s.db.Close() })
	return s
}

func (s *setup) restart() {
	s.t.Helper()
	if s.db != nil {
		s.db.Close()
	}
	db, err := store.Open(ctx, filepath.Join(s.dir, "node.db"))
	if err != nil {
		s.t.Fatal(err)
	}
	s.db = db
	s.Store = New(db, func(fits func(string) bool, create bool) (string, error) {
		return secrets.DataKey([]secrets.Store{s.keychain}, fits, create)
	}, func() Rules { return s.what })
	s.now = func() time.Time { s.clock = s.clock.Add(time.Second); return s.clock }
}

func id(n int) string { return fmt.Sprintf("00000000-0000-4000-8000-%012d", n) }

func said(texts ...string) (out []Message) {
	for i, t := range texts {
		out = append(out, Message{Role: []string{"user", "assistant"}[i%2], Content: t})
	}
	return out
}

func (s *setup) save(n int, title string, from int, m []Message) Conversation {
	s.t.Helper()
	c, err := s.Save(ctx, id(n), title, from, m)
	if err != nil {
		s.t.Fatal(err)
	}
	return c
}

func (s *setup) texts(n int) string {
	s.t.Helper()
	_, m, err := s.Get(ctx, id(n))
	if err != nil {
		s.t.Fatal(err)
	}
	var out []string
	for _, x := range m {
		out = append(out, x.Content)
	}
	return strings.Join(out, "|")
}

// inFiles says whether words are in any file of the data directory.
func (s *setup) inFiles(words []byte) bool {
	s.t.Helper()
	found := false
	err := filepath.WalkDir(s.dir, func(p string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		b, err := os.ReadFile(p)
		found = found || bytes.Contains(b, words)
		return err
	})
	if err != nil {
		s.t.Fatal(err)
	}
	return found
}

func TestAConversationIsThereAfterARestart(t *testing.T) {
	s := start(t)
	at := time.Date(2026, 12, 26, 8, 0, 0, 0, time.UTC)
	answer := Message{Role: "assistant", Content: "24 h 37 min", Reasoning: "Mars…", Model: "Small One", Note: "Stopped", Tokens: 9, PerSecond: 21.5, At: at}
	s.save(1, "  A day\non Mars ", 0, []Message{{Role: "user", Content: "How long is a day on Mars?", At: at}})
	s.save(1, "", 1, []Message{answer})
	s.restart()
	c, m, err := s.Get(ctx, id(1))
	if err != nil {
		t.Fatal(err)
	}
	if c.Title != "A day on Mars" || !c.Own || !c.ChangedAt.After(c.CreatedAt) {
		t.Errorf("the conversation: %+v", c)
	}
	if len(m) != 2 || !reflect.DeepEqual(m[1], answer) {
		t.Errorf("the messages: %+v", m)
	}
}

// The text of a file is kept with its question, encrypted as it is (#296).
func TestFilesAreKeptWithTheirQuestion(t *testing.T) {
	s := start(t)
	files := []File{{Name: "lease.pdf", Text: "three months before"}, {Name: "photo.png", Picture: "data:image/png;base64,cGljdHVyZQ=="}}
	s.save(1, "Lease", 0, []Message{{Role: "user", Files: files}, {Role: "assistant", Content: "Soon"}})
	s.restart()
	if _, m, err := s.Get(ctx, id(1)); err != nil || len(m) != 2 || !reflect.DeepEqual(m[0].Files, files) || m[1].Files != nil {
		t.Errorf("the files: %+v %v", m, err)
	}
	if s.inFiles([]byte("three months")) || s.inFiles([]byte("lease.pdf")) || s.inFiles([]byte("cGljdHVyZQ")) {
		t.Error("a file can be read on the disk")
	}
	var invalid InvalidError
	for name, m := range map[string]Message{"an answer": {Role: "assistant", Files: files}, "too many": {Role: "user", Files: make([]File, MaxFiles+1)},
		"a picture on a website": {Role: "user", Files: []File{{Name: "a", Picture: "https://example.org/a.png"}}},
		"another kind":           {Role: "user", Files: []File{{Name: "a", Picture: "data:image/svg+xml;base64,AAAA"}}}} {
		if _, err := s.Save(ctx, id(2), "", 0, []Message{m}); !errors.As(err, &invalid) {
			t.Errorf("%s with files: %v", name, err)
		}
	}
}

func TestAnEarlierMessageIsChanged(t *testing.T) {
	s := start(t)
	s.save(1, "a", 0, said("one", "two", "three", "four"))
	s.save(1, "", 2, said("other"))
	if got := s.texts(1); got != "one|two|other" {
		t.Errorf("got %s", got)
	}
	if _, err := s.Save(ctx, id(1), "", 4, said("x")); !errors.Is(err, ErrPlace) {
		t.Errorf("a gap: %v", err)
	}
	if got := s.texts(1); got != "one|two|other" {
		t.Errorf("after a refusal: %s", got)
	}
}

func TestTheLastChangedComesFirst(t *testing.T) {
	s := start(t)
	for n := 1; n <= 5; n++ {
		s.save(n, fmt.Sprint("number ", n), 0, said("x"))
	}
	s.save(2, "", 1, said("y")[:1])
	var got []string
	var before *Conversation
	for {
		page, err := s.List(ctx, before, 2)
		if err != nil {
			t.Fatal(err)
		}
		if len(page) == 0 {
			break
		}
		for _, c := range page {
			got = append(got, c.Title)
		}
		before = &page[len(page)-1]
	}
	if want := "number 2,number 5,number 4,number 3,number 1"; strings.Join(got, ",") != want {
		t.Errorf("got %v, want %s", got, want)
	}
}

func TestADeletedConversationIsInNoFile(t *testing.T) {
	s := start(t)
	s.save(1, "private title", 0, said("private words"))
	s.save(2, "other", 0, said("other words"))
	if s.inFiles([]byte("private")) {
		t.Fatal("the files show the text")
	}
	var sealed []byte
	if err := s.db.QueryRow("SELECT body FROM message WHERE conversation_id = ?", id(1)).Scan(&sealed); err != nil {
		t.Fatal(err)
	}
	if !s.inFiles(sealed) {
		t.Fatal("this test looks in the wrong place")
	}
	if _, err := s.Delete(ctx, id(1)); err != nil {
		t.Fatal(err)
	}
	if s.inFiles(sealed) || s.inFiles([]byte(id(1))) {
		t.Error("it is still in a file")
	}
	if _, err := s.Delete(ctx, id(1)); !errors.Is(err, ErrNotFound) {
		t.Errorf("deleting it again: %v", err)
	}
	// An answer that was still being written doesn't bring it back.
	if _, err := s.Save(ctx, id(1), "", 1, said("late")); !errors.Is(err, ErrNotFound) {
		t.Errorf("saving a late answer: %v", err)
	}
	if s.texts(2) != "other words" {
		t.Error("the other conversation has changed")
	}

	// The same for a message that was replaced, and for all of them.
	if err := s.db.QueryRow("SELECT body FROM message WHERE conversation_id = ?", id(2)).Scan(&sealed); err != nil {
		t.Fatal(err)
	}
	s.save(2, "", 0, said("new words"))
	if s.inFiles(sealed) {
		t.Error("the message before is still in a file")
	}
	if n, err := s.DeleteAll(ctx); n != (Deleted{Deleted: 1}) || err != nil {
		t.Errorf("DeleteAll = %+v, %v", n, err)
	}
	if s.inFiles([]byte(id(2))) {
		t.Error("it is still in a file")
	}
}

func TestWithoutTheKey(t *testing.T) {
	s := start(t)
	if list, err := s.List(ctx, nil, 0); err != nil || len(list) != 0 {
		t.Fatalf("a new NODE: %v, %v", list, err)
	}
	if _, err := os.Stat(s.keychain.Path); err == nil {
		t.Fatal("no key is needed before the first conversation")
	}
	s.save(1, "a", 0, said("words"))
	right := s.keychain
	other := secrets.FileStore{Path: filepath.Join(t.TempDir(), "key")}
	if err := other.Set(strings.Repeat("ab", 32)); err != nil {
		t.Fatal(err)
	}
	for _, wrong := range []secrets.FileStore{{Path: filepath.Join(t.TempDir(), "none")}, other} {
		s.keychain = wrong
		s.restart()
		if _, err := s.List(ctx, nil, 0); !errors.Is(err, ErrLocked) {
			t.Errorf("List: %v", err)
		}
		if _, err := s.Save(ctx, id(2), "b", 0, said("x")); !errors.Is(err, ErrLocked) {
			t.Errorf("Save: %v", err)
		}
	}
	if _, err := os.Stat(s.keychain.Path); err != nil {
		t.Fatal("the other key must stay")
	}
	// The keychain is there again: no restart is needed.
	s.keychain = right
	if s.texts(1) != "words" {
		t.Error("the words are gone")
	}
	// Whoever has lost the key can start again.
	s.keychain = secrets.FileStore{Path: filepath.Join(t.TempDir(), "new")}
	s.restart()
	if n, err := s.DeleteAll(ctx); n != (Deleted{Deleted: 1}) || err != nil {
		t.Fatalf("DeleteAll = %+v, %v", n, err)
	}
	s.save(3, "c", 0, said("again"))
	s.restart()
	if s.texts(3) != "again" {
		t.Error("the new conversation can't be read")
	}
}

func TestATextBelongsToItsPlace(t *testing.T) {
	s := start(t)
	s.save(1, "a", 0, said("one", "two"))
	s.save(2, "b", 0, said("three"))
	if _, err := s.db.Exec("UPDATE message SET body = (SELECT body FROM message WHERE conversation_id = ?) WHERE conversation_id = ? AND place = 0", id(2), id(1)); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.Get(ctx, id(1)); err == nil {
		t.Error("a message of another conversation was accepted")
	}
}

func TestWhatIsRefused(t *testing.T) {
	s := start(t)
	for name, c := range map[string]struct {
		id   string
		from int
		m    []Message
	}{
		"no UUID":      {"../x", 0, said("x")},
		"no message":   {id(1), 0, nil},
		"before zero":  {id(1), -1, said("x")},
		"too many":     {id(1), MaxMessages, said("x")},
		"another role": {id(1), 0, []Message{{Role: "system", Content: "x"}}},
	} {
		var invalid InvalidError
		if _, err := s.Save(ctx, c.id, "a", c.from, c.m); !errors.As(err, &invalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	c := s.save(1, strings.Repeat("ü", MaxTitle+5), 0, said("x"))
	if len([]rune(c.Title)) != MaxTitle {
		t.Errorf("a title of %d characters", len([]rune(c.Title)))
	}
}

// Another part of the NODE keeps its secrets with the same key; a text can't
// be moved to another place, nor read as a conversation.
func TestSecretsOfAnotherPart(t *testing.T) {
	s := start(t)
	sealed, err := s.Seal(t.Context(), []byte("hush"), "server/notes")
	if err != nil || strings.Contains(string(sealed), "hush") {
		t.Fatalf("%q %v", sealed, err)
	}
	if text, err := s.Open(t.Context(), sealed, "server/notes"); err != nil || string(text) != "hush" {
		t.Errorf("%q %v", text, err)
	}
	if text, err := s.Open(t.Context(), sealed, "server/other"); err == nil {
		t.Errorf("at another place: %q", text)
	}
}

// Deleting every conversation takes nothing from the other parts of the NODE:
// what they encrypted is still readable after a restart, and with another key
// it isn't.
func TestTheOtherPartsKeepTheirKey(t *testing.T) {
	s := start(t)
	sealed, err := s.Seal(ctx, []byte("hush"), "document/1")
	if err != nil {
		t.Fatal(err)
	}
	s.restart()
	if _, err := s.DeleteAll(ctx); err != nil {
		t.Fatal(err)
	}
	right := s.keychain
	other := secrets.FileStore{Path: filepath.Join(t.TempDir(), "key")}
	if err := other.Set(strings.Repeat("ab", 32)); err != nil {
		t.Fatal(err)
	}
	s.keychain = other
	if text, err := s.Open(ctx, sealed, "document/1"); !errors.Is(err, ErrLocked) {
		t.Fatalf("with another key: %q %v", text, err)
	}
	s.keychain = right
	if text, err := s.Open(ctx, sealed, "document/1"); err != nil || string(text) != "hush" {
		t.Fatalf("%q %v", text, err)
	}
	// From now on it is the one that counts again.
	s.keychain = other
	s.restart()
	if _, err := s.Save(ctx, id(1), "a", 0, said("x")); !errors.Is(err, ErrLocked) {
		t.Fatal(err)
	}
}

// A source of an answer is kept with it: where it is in the documents.
func TestAnAnswerKeepsItsSources(t *testing.T) {
	s := start(t)
	m := said("How long?", "Three months [1].")
	m[1].Cited, m[1].Sources = true, []Source{{Number: 1, Document: "d", Name: "lease.docx", Passage: 2, Heading: "Notice"}}
	s.save(1, "a", 0, m)
	_, got, err := s.Get(ctx, id(1))
	if err != nil || !got[1].Cited || len(got[1].Sources) != 1 || got[1].Sources[0] != m[1].Sources[0] {
		t.Fatalf("%+v %v", got, err)
	}
	if s.inFiles([]byte("lease.docx")) {
		t.Error("the name of the document can be read in the database")
	}
}

// #296: a conversation keeps a copy of the instructions that it began with.
func TestAConversationKeepsItsInstructions(t *testing.T) {
	s := start(t)
	told := func(n int) string {
		t.Helper()
		c, _, err := s.Get(ctx, id(n))
		if err != nil {
			t.Fatal(err)
		}
		if c.Instructions == nil {
			return ""
		}
		return c.Instructions.Name + ": " + c.Instructions.Text
	}
	with := func(from int, m []Message, i *preset.Instructions) error {
		_, err := s.SaveWith(ctx, id(1), "", from, m, i)
		return err
	}
	if err := with(0, said("Hello"), &preset.Instructions{Name: "Short", Text: "Answer in Ottilie's words."}); err != nil {
		t.Fatal(err)
	}
	s.save(1, "", 1, said("x", "y")[1:]) // without naming them
	s.restart()
	if got := told(1); got != "Short: Answer in Ottilie's words." {
		t.Fatal(got)
	}
	for _, f := range []string{"node.db", "node.db-wal"} {
		if b, _ := os.ReadFile(filepath.Join(s.dir, f)); bytes.Contains(b, []byte("Ottilie")) {
			t.Fatal("they are readable in " + f)
		}
	}
	if err := with(2, said("More"), &preset.Instructions{Name: "no text"}); !errors.Is(err, preset.ErrInvalid) {
		t.Fatal(err)
	}
	if err := with(2, said("More"), &preset.Instructions{}); err != nil || told(1) != "" {
		t.Fatalf("empty takes them away: %v %q", err, told(1))
	}
	s.save(2, "", 0, said("Another"))
	if told(2) != "" {
		t.Fatal("another conversation has none")
	}
}

func TestWhatTheOrganisationKeepsHasTheInstructionsOfThen(t *testing.T) {
	s := start(t)
	s.what = Rules{Organisation: "ca-x", Rule: policy.ChatRule{PeopleDelete: "no"}}
	old, now := &preset.Instructions{Name: "a", Text: "the old ones"}, &preset.Instructions{Name: "b", Text: "the new ones"}
	if _, err := s.SaveWith(ctx, id(1), "", 0, said("First"), old); err != nil {
		t.Fatal(err)
	}
	if _, err := s.SaveWith(ctx, id(1), "", 0, said("Changed"), now); err != nil {
		t.Fatal(err)
	}
	var kept string
	if err := s.db.QueryRow("SELECT id FROM conversation WHERE hidden_at IS NOT NULL").Scan(&kept); err != nil {
		t.Fatal(err)
	}
	seal, err := s.unlocked(ctx, false)
	if err != nil {
		t.Fatal(err)
	}
	var there [2]*preset.Instructions
	if err := s.db.Do(ctx, func(tx *sql.Tx) (err error) {
		for i, which := range []string{kept, id(1)} {
			if there[i], err = toldIn(ctx, tx, seal, which); err != nil {
				return err
			}
		}
		return nil
	}); err != nil || there[0] == nil || *there[0] != *old || *there[1] != *now {
		t.Fatalf("%v %v %v", there[0], there[1], err)
	}
}
