package secrets

import (
	"context"
	"errors"
	"path/filepath"
	"strings"
	"testing"
)

func anyKey(string) bool { return true }

func TestDataKeyIsMadeOnceAndNeverReplaced(t *testing.T) {
	broken := MacKeychain{Of: DataAccount, Run: func(context.Context, string, string, ...string) ([]byte, error) {
		return nil, errors.New("locked")
	}}
	file := FileStore{Path: filepath.Join(t.TempDir(), "data-key")}
	stores := []Store{broken, file}
	if _, err := DataKey(stores, anyKey, false); err == nil {
		t.Fatal("there is no key yet")
	}
	key, err := DataKey(stores, anyKey, true)
	if err != nil || !ValidToken(key) {
		t.Fatalf("%q, %v", key, err)
	}
	if again, err := DataKey(stores, anyKey, true); err != nil || again != key {
		t.Fatalf("a second call: %q, %v", again, err)
	}
	other := func(k string) bool { return k != key }
	if _, err := DataKey(stores, other, false); err == nil {
		t.Fatal("another key was given")
	}
	if now, _ := file.Get(); now != key {
		t.Fatal("the key was replaced")
	}
}

// A keychain that says yes but keeps nothing doesn't get the only copy.
func TestDataKeyMustBeReadableAgain(t *testing.T) {
	forgets := SecretService{Of: DataAccount, Run: func(context.Context, string, string, ...string) ([]byte, error) {
		return nil, nil
	}}
	file := FileStore{Path: filepath.Join(t.TempDir(), "data-key")}
	key, err := DataKey([]Store{forgets, file}, anyKey, true)
	if err != nil {
		t.Fatal(err)
	}
	if now, _ := file.Get(); now != key {
		t.Fatal("the key is nowhere")
	}
}

func TestDataKeyHasAnEntryOfItsOwn(t *testing.T) {
	entries := map[string]string{}
	run := func(_ context.Context, stdin, _ string, args ...string) ([]byte, error) {
		account := args[len(args)-1]
		if args[0] == "store" {
			entries[account] = stdin
		}
		return []byte(entries[account]), nil
	}
	token, data := SecretService{Run: run}, SecretService{Run: run, Of: DataAccount}
	a, b := strings.Repeat("a", 64), strings.Repeat("b", 64)
	if err := errors.Join(token.Set(a), data.Set(b)); err != nil {
		t.Fatal(err)
	}
	if entries[Account] != a || entries[DataAccount] != b {
		t.Fatalf("the entries: %v", entries)
	}
}
