package secrets

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

const goodTok = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

type memStore struct {
	name    string
	val     string
	getErr  error
	setErr  error
	setCall int
}

func (m *memStore) Name() string { return m.name }
func (m *memStore) Get() (string, error) {
	if m.getErr != nil {
		return "", m.getErr
	}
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

func TestNewTokenIs32RandomBytes(t *testing.T) {
	seen := map[string]bool{}
	for i := 0; i < 100; i++ {
		tok, err := NewToken()
		if err != nil || !ValidToken(tok) || seen[tok] {
			t.Fatalf("bad or repeated token %q %v", tok, err)
		}
		seen[tok] = true
	}
}

func TestValidToken(t *testing.T) {
	for _, bad := range []string{"", "abc", strings.ToUpper(goodTok), goodTok + "0", goodTok[:63] + "g", " " + goodTok} {
		if ValidToken(bad) {
			t.Errorf("%q must be invalid", bad)
		}
	}
}

func TestLoadOrCreateCreatesOnceThenReuses(t *testing.T) {
	st := &memStore{name: "mem"}
	r1, err := LoadOrCreate(st)
	if err != nil || r1.Backend != "mem" || !r1.Created {
		t.Fatal(r1, err)
	}
	r2, _ := LoadOrCreate(st)
	if r1.Token != r2.Token || r2.Created || st.setCall != 1 {
		t.Errorf("second call must reuse the token (sets=%d)", st.setCall)
	}
}

func TestCorruptValueIsReplacedAndReported(t *testing.T) {
	st := &memStore{name: "kc", val: "not-a-token"}
	r, err := LoadOrCreate(st)
	if err != nil || !ValidToken(r.Token) || r.Replaced != "kc" {
		t.Fatalf("%+v %v", r, err)
	}
}

func TestFallsThroughToFileWhenKeychainUnavailable(t *testing.T) {
	bad := &memStore{name: "keychain", setErr: errors.New("no secret service")}
	file := FileStore{Path: filepath.Join(t.TempDir(), "sub", "tok")}
	r, err := LoadOrCreate(bad, file)
	if err != nil || r.Backend != "file" {
		t.Fatalf("want file fallback, got %+v %v", r, err)
	}
	got, _ := file.Get()
	if got != r.Token {
		t.Errorf("file holds %q want %q", got, r.Token)
	}
	if runtime.GOOS != "windows" {
		fi, _ := os.Stat(file.Path)
		if fi.Mode().Perm() != 0o600 {
			t.Errorf("token file mode %v, want 0600", fi.Mode().Perm())
		}
		di, _ := os.Stat(filepath.Dir(file.Path))
		if di.Mode().Perm() != 0o700 {
			t.Errorf("token dir mode %v, want 0700", di.Mode().Perm())
		}
	}
	ents, _ := os.ReadDir(filepath.Dir(file.Path))
	if len(ents) != 1 {
		t.Errorf("temp files left behind: %v", ents)
	}
}

func TestFileStoreEmptyOrCorruptFile(t *testing.T) {
	dir := t.TempDir()
	for name, content := range map[string]string{"empty": "", "short": "abc\n", "garbage": "\x00\x01"} {
		p := filepath.Join(dir, name)
		os.WriteFile(p, []byte(content), 0o600)
		if _, err := (FileStore{Path: p}).Get(); !errors.Is(err, ErrCorrupt) {
			t.Errorf("%s: want ErrCorrupt, got %v", name, err)
		}
		r, err := LoadOrCreate(FileStore{Path: p})
		if err != nil || !r.Created || r.Replaced != "file" {
			t.Errorf("%s: corrupt file must be replaced: %+v %v", name, r, err)
		}
	}
	if _, err := (FileStore{Path: filepath.Join(dir, "missing")}).Get(); !errors.Is(err, ErrNotFound) {
		t.Errorf("missing: %v", err)
	}
	if err := (FileStore{Path: filepath.Join(dir, "x")}).Set("nope"); !errors.Is(err, ErrCorrupt) {
		t.Errorf("Set must refuse a malformed token: %v", err)
	}
}

func TestFileStoreRefusesSymlinks(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("creating symlinks needs a privilege on Windows; the Lstat check is the same code path")
	}
	dir := t.TempDir()
	target := filepath.Join(dir, "attacker-readable")
	os.WriteFile(target, []byte(goodTok), 0o644)
	link := filepath.Join(dir, "tok")
	if err := os.Symlink(target, link); err != nil {
		t.Fatal(err)
	}
	fs := FileStore{Path: link}
	if _, err := fs.Get(); !errors.Is(err, ErrSymlink) {
		t.Errorf("Get through a symlink must be refused, got %v", err)
	}
	if err := fs.Set(goodTok); !errors.Is(err, ErrSymlink) {
		t.Errorf("Set through a symlink must be refused, got %v", err)
	}
	if _, err := LoadOrCreate(fs); err == nil {
		t.Error("LoadOrCreate must fail rather than follow the link")
	}
}

func TestAllStoresFailingIsAnError(t *testing.T) {
	_, err := LoadOrCreate(&memStore{name: "a", setErr: errors.New("x")})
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
	if err := s.Set(goodTok); err != nil {
		t.Fatal(err)
	}
	if gotStdin != goodTok || strings.Contains(strings.Join(gotArgs, " "), goodTok) {
		t.Errorf("token must go via stdin only: stdin=%q args=%v", gotStdin, gotArgs)
	}
	want := []string{"secret-tool", "store", "--label=NETTRADES Node API token", "service", Service, "account", Account}
	if strings.Join(gotArgs, "|") != strings.Join(want, "|") {
		t.Errorf("args %v want %v", gotArgs, want)
	}
}

func TestMacKeychainCommands(t *testing.T) {
	var calls [][]string
	m := MacKeychain{Run: func(_ context.Context, _ string, name string, args ...string) ([]byte, error) {
		calls = append(calls, append([]string{name}, args...))
		if args[0] == "find-generic-password" {
			return []byte(goodTok + "\n"), nil
		}
		return nil, nil
	}}
	if err := m.Set(goodTok); err != nil {
		t.Fatal(err)
	}
	if v, _ := m.Get(); v != goodTok {
		t.Errorf("Get = %q", v)
	}
	if strings.Join(calls[0][:7], "|") != "security|add-generic-password|-U|-s|ai.nettrades.node|-a|daemon-api-token" {
		t.Errorf("unexpected set command %v", calls[0])
	}
	if strings.Join(calls[1], "|") != "security|find-generic-password|-s|ai.nettrades.node|-a|daemon-api-token|-w" {
		t.Errorf("unexpected get command %v", calls[1])
	}
}

func TestKeychainCorruptValue(t *testing.T) {
	s := SecretService{Run: func(context.Context, string, string, ...string) ([]byte, error) { return []byte("junk\n"), nil }}
	if _, err := s.Get(); !errors.Is(err, ErrCorrupt) {
		t.Errorf("want ErrCorrupt, got %v", err)
	}
	miss := SecretService{Run: func(context.Context, string, string, ...string) ([]byte, error) {
		return nil, errors.New("exit status 1")
	}}
	if _, err := miss.Get(); !errors.Is(err, ErrNotFound) {
		t.Errorf("want ErrNotFound, got %v", err)
	}
}

// The same vectors are asserted by launcher/test/node-daemon.test.js.
func TestLocationsContract(t *testing.T) {
	b, err := os.ReadFile(filepath.Join("testdata", "contract.json"))
	if err != nil {
		t.Fatal(err)
	}
	var c struct {
		Service, Account string
		Vectors          []struct {
			Env struct {
				GOOS         string `json:"goos"`
				Home         string `json:"home"`
				XDG          string `json:"xdg_config"`
				LocalAppData string `json:"local_app_data"`
				ProgramData  string `json:"program_data"`
			} `json:"env"`
			Want Locations `json:"want"`
		}
	}
	if err := json.Unmarshal(b, &c); err != nil {
		t.Fatal(err)
	}
	if c.Service != Service || c.Account != Account {
		t.Errorf("contract names %q/%q differ from code %q/%q", c.Service, c.Account, Service, Account)
	}
	if len(c.Vectors) < 4 {
		t.Fatal("contract has too few vectors")
	}
	for _, v := range c.Vectors {
		got := LocationsFor(Env{GOOS: v.Env.GOOS, Home: v.Env.Home, XDGConfig: v.Env.XDG,
			LocalAppData: v.Env.LocalAppData, ProgramData: v.Env.ProgramData})
		if got != v.Want {
			t.Errorf("%s:\n got  %+v\n want %+v", v.Env.GOOS, got, v.Want)
		}
	}
}
