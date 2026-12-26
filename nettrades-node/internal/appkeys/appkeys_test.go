package appkeys

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"testing"
	"time"
)

var t0 = time.Date(2026, 12, 18, 9, 0, 0, 0, time.UTC)

func newStore(t *testing.T) (*Store, string) {
	t.Helper()
	p := filepath.Join(t.TempDir(), "keys.json")
	s, err := Open(p)
	if err != nil {
		t.Fatal(err)
	}
	s.now = func() time.Time { return t0 }
	return s, p
}

func TestCreatedKeyHasTheFormatAndOnlyItsHashIsStored(t *testing.T) {
	s, p := newStore(t)
	plain, k, err := s.Create("editor", []string{ScopeInference}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if !regexp.MustCompile(`^ntk_[A-Za-z0-9_-]{43}$`).MatchString(plain) {
		t.Fatalf("bad key format: %q", plain)
	}
	if k.Last4 != plain[len(plain)-4:] {
		t.Fatalf("Last4 = %q, want the key's last 4 characters", k.Last4)
	}
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(b), plain) || strings.Contains(string(b), plain[4:20]) {
		t.Fatal("the key itself must never be stored")
	}
	sum := sha256.Sum256([]byte(plain))
	if !strings.Contains(string(b), hex.EncodeToString(sum[:])) {
		t.Fatal("the SHA-256 hash of the key must be stored")
	}
	if fi, _ := os.Stat(p); runtime.GOOS != "windows" && fi.Mode().Perm()&0o077 != 0 {
		t.Fatalf("keys file mode = %v, want no group or other access", fi.Mode().Perm())
	}
}

func TestVerify(t *testing.T) {
	s, p := newStore(t)
	past := t0.Add(-time.Minute)
	future := t0.Add(time.Hour)
	valid, _, _ := s.Create("valid", []string{ScopeInference, ScopeModelsRead}, &future)
	expired, _, _ := s.Create("expired", []string{ScopeInference}, &past)
	modelsOnly, _, _ := s.Create("models-only", []string{ScopeModelsRead}, nil)
	revoked, rk, _ := s.Create("revoked", []string{ScopeInference}, nil)
	if err := s.Revoke(rk.ID); err != nil {
		t.Fatal(err)
	}

	cases := []struct {
		name, key, scope string
		want             error
	}{
		{"valid key, allowed scope", valid, ScopeInference, nil},
		{"valid key, other allowed scope", valid, ScopeModelsRead, nil},
		{"expired", expired, ScopeInference, ErrInvalid},
		{"revoked", revoked, ScopeInference, ErrInvalid},
		{"unknown", "ntk_" + strings.Repeat("A", 43), ScopeInference, ErrInvalid},
		{"not a key", "hello", ScopeInference, ErrInvalid},
		{"scope not granted", modelsOnly, ScopeInference, ErrScope},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			_, err := s.Verify(c.key, c.scope)
			if !errors.Is(err, c.want) {
				t.Fatalf("Verify = %v, want %v", err, c.want)
			}
		})
	}

	// Keys survive a restart, and a revoked key stays revoked.
	s2, err := Open(p)
	if err != nil {
		t.Fatal(err)
	}
	s2.now = func() time.Time { return t0 }
	if _, err := s2.Verify(valid, ScopeInference); err != nil {
		t.Fatalf("after reopening: %v", err)
	}
	if _, err := s2.Verify(revoked, ScopeInference); !errors.Is(err, ErrInvalid) {
		t.Fatalf("revoked key after reopening: %v", err)
	}
}

func TestVerifyRecordsLastUsed(t *testing.T) {
	s, _ := newStore(t)
	plain, k, _ := s.Create("editor", []string{ScopeInference}, nil)
	if k.LastUsed != nil {
		t.Fatal("a new key has not been used")
	}
	if _, err := s.Verify(plain, ScopeInference); err != nil {
		t.Fatal(err)
	}
	list := s.List()
	if len(list) != 1 || list[0].LastUsed == nil || !list[0].LastUsed.Equal(t0) {
		t.Fatalf("LastUsed not recorded: %+v", list)
	}
}

func TestCreateValidates(t *testing.T) {
	s, _ := newStore(t)
	bad := []struct {
		name   string
		scopes []string
	}{
		{"", []string{ScopeInference}},
		{strings.Repeat("x", 65), []string{ScopeInference}},
		{"line\nbreak", []string{ScopeInference}},
		{"ok", nil},
		{"ok", []string{"admin"}},
	}
	for _, b := range bad {
		if _, _, err := s.Create(b.name, b.scopes, nil); err == nil {
			t.Errorf("Create(%q, %v) should fail", b.name, b.scopes)
		}
	}
	if len(s.List()) != 0 {
		t.Fatal("nothing should have been stored")
	}
}

func TestRevokeUnknownKey(t *testing.T) {
	s, _ := newStore(t)
	if err := s.Revoke("nope"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("Revoke(unknown) = %v, want ErrNotFound", err)
	}
}

func TestListNeverCarriesTheHash(t *testing.T) {
	s, _ := newStore(t)
	plain, _, _ := s.Create("editor", []string{ScopeInference}, nil)
	sum := sha256.Sum256([]byte(plain))
	for _, k := range s.List() {
		if strings.Contains(k.Name+k.ID+k.Last4, hex.EncodeToString(sum[:])) {
			t.Fatal("List must not expose the hash")
		}
	}
}

func TestCorruptFileIsAnError(t *testing.T) {
	p := filepath.Join(t.TempDir(), "keys.json")
	if err := os.WriteFile(p, []byte("{not json"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := Open(p); err == nil {
		t.Fatal("a corrupt keys file must not open as an empty store")
	}
}
