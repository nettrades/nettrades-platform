package preset_test

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/preset"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

// #296: instructions that a person saves for the model, with the real key and
// the real database.

type node struct {
	*preset.Store
	db     *store.DB
	dir    string
	locked bool
}

func open(t *testing.T, n *node) {
	t.Helper()
	if n.db != nil {
		n.db.Close()
	}
	db, err := store.Open(t.Context(), filepath.Join(n.dir, "node.db"))
	if err != nil {
		t.Fatal(err)
	}
	n.db = db
	t.Cleanup(func() { db.Close() })
	vault := history.New(db, func(fits func(string) bool, _ bool) (string, error) {
		if key := strings.Repeat("ab", 32); !n.locked && fits(key) {
			return key, nil
		}
		return "", errors.New("the keychain is closed")
	}, func() history.Rules { return history.Rules{} })
	n.Store = preset.New(db, vault)
}

func id(n int) string { return fmt.Sprintf("00000000-0000-4000-8000-%012d", n) }

func TestSavedChangedAndDeleted(t *testing.T) {
	ctx, n := t.Context(), &node{dir: t.TempDir()}
	open(t, n)
	if all, err := n.List(ctx); err != nil || all == nil || len(all) != 0 {
		t.Fatalf("none at first, as an empty list: %v %v", all, err)
	}
	const secret = "Marmalade for Ottilie"
	for i, p := range []preset.Instructions{{"  simple \n English ", " " + secret + "\n"}, {"Code", "Only code."}} {
		for range 2 { // the same again changes nothing
			if _, err := n.Put(ctx, id(i), p); err != nil {
				t.Fatal(err)
			}
		}
	}
	open(t, n) // after a restart
	all, err := n.List(ctx)
	if err != nil || len(all) != 2 || all[0].Name != "Code" || all[1].Name != "simple English" || all[1].Text != secret {
		t.Fatalf("by their names, and clean: %+v %v", all, err)
	}
	inFile := func(text string) bool {
		files, _ := filepath.Glob(filepath.Join(n.dir, "*"))
		for _, f := range files {
			if b, _ := os.ReadFile(f); strings.Contains(string(b), text) {
				return true
			}
		}
		return false
	}
	if inFile(secret) || inFile("simple English") {
		t.Fatal("they are readable in the file")
	}
	if p, err := n.Put(ctx, id(1), preset.Instructions{Name: "Code", Text: "New."}); err != nil || p.Text != "New." {
		t.Fatalf("%+v %v", p, err)
	}
	if err := n.Delete(ctx, id(0)); err != nil {
		t.Fatal(err)
	}
	if err := n.Delete(ctx, id(0)); !errors.Is(err, preset.ErrNotFound) {
		t.Fatalf("there is none any more: %v", err)
	}
	if all, _ := n.List(ctx); len(all) != 1 || all[0].Text != "New." {
		t.Fatalf("%+v", all)
	}
}

func TestWithoutTheKeyItSaysSo(t *testing.T) {
	ctx, n := t.Context(), &node{dir: t.TempDir()}
	open(t, n)
	if _, err := n.Put(ctx, id(1), preset.Instructions{Name: "a", Text: "b"}); err != nil {
		t.Fatal(err)
	}
	n.locked = true
	open(t, n)
	if all, err := n.List(ctx); !errors.Is(err, history.ErrLocked) {
		t.Fatalf("an empty list would look as if they were lost: %v %v", all, err)
	}
	if _, err := n.Put(ctx, id(2), preset.Instructions{Name: "a", Text: "b"}); !errors.Is(err, history.ErrLocked) {
		t.Fatal(err)
	}
}

func TestWhatCannotBeSaved(t *testing.T) {
	ctx, n := t.Context(), &node{dir: t.TempDir()}
	open(t, n)
	ok := preset.Instructions{Name: strings.Repeat("ä", preset.MaxName), Text: strings.Repeat("ä", preset.MaxText)}
	if _, err := n.Put(ctx, id(1), ok); err != nil {
		t.Fatalf("the longest: %v", err)
	}
	for _, bad := range []preset.Instructions{
		{"", "text"}, {" \u200b\n", "text"}, {"name", " \n"}, {ok.Name + "x", "text"}, {"name", ok.Text + "x"},
	} {
		if _, err := n.Put(ctx, id(2), bad); !errors.Is(err, preset.ErrInvalid) {
			t.Errorf("%.20q %.20q: %v", bad.Name, bad.Text, err)
		}
	}
	if _, err := n.Put(ctx, "../x", ok); !errors.Is(err, preset.ErrInvalid) {
		t.Error(err)
	}
	for i := 2; i <= preset.Most; i++ {
		if _, err := n.Put(ctx, id(i), preset.Instructions{Name: "n", Text: "t"}); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := n.Put(ctx, id(999), preset.Instructions{Name: "n", Text: "t"}); !errors.Is(err, preset.ErrInvalid) {
		t.Errorf("one too many: %v", err)
	}
	if _, err := n.Put(ctx, id(5), preset.Instructions{Name: "n", Text: "changed"}); err != nil {
		t.Errorf("one that is there can still be changed: %v", err)
	}
}
