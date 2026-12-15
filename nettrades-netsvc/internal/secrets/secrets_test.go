package secrets

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

type memStore struct {
	name    string
	val     string
	setErr  error
	setCall int
}

func (m *memStore) Name() string { return m.name }
func (m *memStore) Get() (string, error) {
	if m.val == "" {
		return "", ErrNotFound
	}
	return m.val, nil
}
func (m *memStore) Set(t string) error {
	m.setCall++
	if m.setErr != nil {
		return m.setErr
	}
	m.val = t
	return nil
}

func TestNewTokenIsRandom64Hex(t *testing.T) {
	a, _ := NewToken()
	b, _ := NewToken()
	if len(a) != 64 || a == b {
		t.Fatalf("want two distinct 64-char tokens, got %q %q", a, b)
	}
}

func TestLoadOrCreateCreatesOnceThenReuses(t *testing.T) {
	st := &memStore{name: "mem"}
	t1, be, err := LoadOrCreate(st)
	if err != nil || be != "mem" || t1 == "" {
		t.Fatal(t1, be, err)
	}
	t2, _, _ := LoadOrCreate(st)
	if t1 != t2 || st.setCall != 1 {
		t.Errorf("second call must reuse the token (sets=%d)", st.setCall)
	}
}

func TestFallsThroughToFileWhenKeychainUnavailable(t *testing.T) {
	bad := &memStore{name: "keychain", setErr: errors.New("no secret service")}
	file := FileStore{Path: filepath.Join(t.TempDir(), "sub", "tok")}
	tok, be, err := LoadOrCreate(bad, file)
	if err != nil || be != "file" {
		t.Fatalf("want file fallback, got %q %v", be, err)
	}
	got, _ := file.Get()
	if got != tok {
		t.Errorf("file holds %q want %q", got, tok)
	}
	if runtime.GOOS != "windows" {
		fi, _ := os.Stat(file.Path)
		if fi.Mode().Perm() != 0o600 {
			t.Errorf("token file mode %v, want 0600", fi.Mode().Perm())
		}
	}
}

func TestAllStoresFailingIsAnError(t *testing.T) {
	_, _, err := LoadOrCreate(&memStore{name: "a", setErr: errors.New("x")})
	if err == nil || !strings.Contains(err.Error(), "a: x") {
		t.Errorf("want an error naming the store, got %v", err)
	}
}

func TestSecretServiceKeepsTokenOutOfArgv(t *testing.T) {
	var gotArgs []string
	var gotStdin string
	s := SecretService{Run: func(_ context.Context, stdin, name string, args ...string) ([]byte, error) {
		gotStdin, gotArgs = stdin, append([]string{name}, args...)
		return nil, nil
	}}
	if err := s.Set("SECRET"); err != nil {
		t.Fatal(err)
	}
	if gotStdin != "SECRET" || strings.Contains(strings.Join(gotArgs, " "), "SECRET") {
		t.Errorf("token must go via stdin only: stdin=%q args=%v", gotStdin, gotArgs)
	}
	if gotArgs[0] != "secret-tool" || gotArgs[1] != "store" {
		t.Errorf("unexpected command %v", gotArgs)
	}
}

func TestMacKeychainCommands(t *testing.T) {
	var calls [][]string
	m := MacKeychain{Run: func(_ context.Context, _ string, name string, args ...string) ([]byte, error) {
		calls = append(calls, append([]string{name}, args...))
		if args[0] == "find-generic-password" {
			return []byte("tok\n"), nil
		}
		return nil, nil
	}}
	if err := m.Set("tok"); err != nil {
		t.Fatal(err)
	}
	if v, _ := m.Get(); v != "tok" {
		t.Errorf("Get = %q", v)
	}
	if calls[0][0] != "security" || calls[0][1] != "add-generic-password" || calls[0][2] != "-U" {
		t.Errorf("unexpected set command %v", calls[0])
	}
}

func TestSecretServiceLookupMissIsNotFound(t *testing.T) {
	s := SecretService{Run: func(context.Context, string, string, ...string) ([]byte, error) {
		return nil, errors.New("exit status 1")
	}}
	if _, err := s.Get(); !errors.Is(err, ErrNotFound) {
		t.Errorf("want ErrNotFound, got %v", err)
	}
}
