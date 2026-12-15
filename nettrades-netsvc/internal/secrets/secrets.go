// =============================================================================
// FILE: nettrades-netsvc/internal/secrets/secrets.go
// PURPOSE:
//   Holds the daemon API bearer token in the OS keychain (issue #70):
//     macOS    Keychain        via /usr/bin/security
//     Linux    Secret Service  via secret-tool (libsecret)
//     Windows  DPAPI           (CryptProtectData, current-user scope)
//   If the OS store is unavailable (headless Linux, no secret service) the
//   token falls back to a 0600 file, and the backend name says so, so the
//   Launcher and the logs can tell the user the token is not in a keychain.
//   The token is never written to .env (README-AGENT rules 18 and 24).
//
//   CONTRACT WITH THE LAUNCHER: the service/account names and every path in
//   Locations() must match launcher/node-daemon.js exactly. Both sides are
//   tested against the same vectors in testdata/contract.json.
//
//   TOKEN FORMAT: exactly 64 lowercase hex characters (32 bytes from
//   crypto/rand). Anything else read from a store (empty file, truncated
//   write, hand-edited value) is ErrCorrupt; LoadOrCreate then replaces it
//   with a fresh token and reports that it did.
//
//   FILE STORE SAFETY: the token file is written to a temp file created with
//   O_CREATE|O_EXCL and mode 0600 in the same directory, fsynced, then
//   renamed over the target. A symlink at the target path is refused on both
//   read and write, so a planted link cannot redirect the token.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package secrets

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

const (
	Service = "ai.nettrades.node"
	Account = "daemon-api-token"
)

var (
	// ErrNotFound means the store works but holds no token yet.
	ErrNotFound = errors.New("secrets: token not found")
	// ErrCorrupt means the store holds something that is not a valid token.
	ErrCorrupt = errors.New("secrets: stored token is corrupt")
	// ErrSymlink means the token path is a symbolic link and was refused.
	ErrSymlink = errors.New("secrets: token path is a symlink; refusing")
)

var tokenRE = regexp.MustCompile(`^[0-9a-f]{64}$`)

// ValidToken reports whether s has the token format.
func ValidToken(s string) bool { return tokenRE.MatchString(s) }

// Store is one place a token can live.
type Store interface {
	Name() string
	Get() (string, error)
	Set(token string) error
}

// NewToken returns 32 random bytes from crypto/rand, hex encoded.
func NewToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", fmt.Errorf("secrets: random: %w", err)
	}
	return hex.EncodeToString(b), nil
}

// Result describes what LoadOrCreate did.
type Result struct {
	Token    string
	Backend  string
	Created  bool   // a new token was generated
	Replaced string // non-empty: name of a store whose corrupt value was replaced
}

// LoadOrCreate returns the stored token, creating and storing one on first
// run. Stores are tried in order. A store holding a corrupt value is
// overwritten (its name is reported in Result.Replaced).
func LoadOrCreate(stores ...Store) (Result, error) {
	var corrupt string
	for _, s := range stores {
		t, err := s.Get()
		switch {
		case err == nil && ValidToken(t):
			return Result{Token: t, Backend: s.Name()}, nil
		case err == nil || errors.Is(err, ErrCorrupt):
			if corrupt == "" {
				corrupt = s.Name()
			}
		}
	}
	token, err := NewToken()
	if err != nil {
		return Result{}, err
	}
	var errs []string
	for _, s := range stores {
		if serr := s.Set(token); serr != nil {
			errs = append(errs, s.Name()+": "+serr.Error())
			continue
		}
		return Result{Token: token, Backend: s.Name(), Created: true, Replaced: corrupt}, nil
	}
	return Result{}, fmt.Errorf("secrets: no store could save the token: %s", strings.Join(errs, "; "))
}

// FileStore is the fallback, and the Windows service store.
type FileStore struct{ Path string }

func (f FileStore) Name() string { return "file" }

func (f FileStore) Get() (string, error) {
	fi, err := os.Lstat(f.Path)
	if os.IsNotExist(err) {
		return "", ErrNotFound
	}
	if err != nil {
		return "", err
	}
	if fi.Mode()&os.ModeSymlink != 0 {
		return "", ErrSymlink
	}
	if !fi.Mode().IsRegular() {
		return "", ErrCorrupt
	}
	b, err := os.ReadFile(f.Path)
	if err != nil {
		return "", err
	}
	t := strings.TrimSpace(string(b))
	if !ValidToken(t) {
		return "", ErrCorrupt
	}
	return t, nil
}

func (f FileStore) Set(token string) error {
	if !ValidToken(token) {
		return ErrCorrupt
	}
	dir := filepath.Dir(f.Path)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	if fi, err := os.Lstat(f.Path); err == nil && fi.Mode()&os.ModeSymlink != 0 {
		return ErrSymlink
	}
	// os.CreateTemp opens with O_RDWR|O_CREATE|O_EXCL and mode 0600.
	tmp, err := os.CreateTemp(dir, ".token-*")
	if err != nil {
		return err
	}
	name := tmp.Name()
	defer os.Remove(name) // no-op after a successful rename
	if err := tmp.Chmod(0o600); err != nil {
		tmp.Close()
		return err
	}
	if _, err := tmp.WriteString(token + "\n"); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(name, f.Path)
}

// Env is the subset of the environment the path rules need.
type Env struct {
	GOOS         string
	Home         string
	XDGConfig    string // $XDG_CONFIG_HOME
	LocalAppData string // %LOCALAPPDATA%
	ProgramData  string // %PROGRAMDATA%
}

// CurrentEnv reads Env from the running process.
func CurrentEnv(goos string) Env {
	h, _ := os.UserHomeDir()
	return Env{
		GOOS: goos, Home: h,
		XDGConfig:    os.Getenv("XDG_CONFIG_HOME"),
		LocalAppData: os.Getenv("LOCALAPPDATA"),
		ProgramData:  os.Getenv("PROGRAMDATA"),
	}
}

// Locations are the token locations for one OS. Empty strings mean "not
// applicable on this OS".
type Locations struct {
	Keychain     string `json:"keychain"`      // "macos-keychain" | "secret-service" | "windows-dpapi"
	DPAPIFile    string `json:"dpapi_file"`    // Windows: encrypted blob
	FallbackFile string `json:"fallback_file"` // 0600 plaintext fallback
	ServiceFile  string `json:"service_file"`  // Windows service mode token
}

// join uses the separator of the TARGET OS, not the host, so the contract
// vectors are testable on any host.
func join(goos string, parts ...string) string {
	sep := "/"
	if goos == "windows" {
		sep = `\`
	}
	return strings.Join(parts, sep)
}

// LocationsFor computes every token location for env. This is the single
// definition; launcher/node-daemon.js tokenLocations() mirrors it.
func LocationsFor(e Env) Locations {
	switch e.GOOS {
	case "windows":
		l := Locations{Keychain: "windows-dpapi"}
		if e.LocalAppData != "" {
			l.DPAPIFile = join("windows", e.LocalAppData, "NETTRADES", "node-token.dpapi")
			l.FallbackFile = join("windows", e.LocalAppData, "NETTRADES", "node-token")
		}
		if e.ProgramData != "" {
			l.ServiceFile = join("windows", e.ProgramData, "NETTRADES", "node", "token")
		}
		return l
	case "darwin":
		return Locations{
			Keychain:     "macos-keychain",
			FallbackFile: join("darwin", e.Home, "Library", "Application Support", "NETTRADES", "node-token"),
		}
	default:
		base := e.XDGConfig
		if base == "" {
			base = join(e.GOOS, e.Home, ".config")
		}
		return Locations{Keychain: "secret-service", FallbackFile: join(e.GOOS, base, "NETTRADES", "node-token")}
	}
}

// Default returns the production store chain for this OS: keychain first,
// then the 0600 fallback file.
func Default() ([]Store, error) {
	l := LocationsFor(CurrentEnv(goos))
	chain := osStores(l)
	if l.FallbackFile == "" {
		return nil, errors.New("secrets: cannot determine a token location (HOME/LOCALAPPDATA unset)")
	}
	return append(chain, FileStore{Path: filepath.FromSlash(l.FallbackFile)}), nil
}
