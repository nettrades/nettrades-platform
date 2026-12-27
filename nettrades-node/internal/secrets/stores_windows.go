//go:build windows

package secrets

import (
	"fmt"
	"os"
	"path/filepath"
	"unsafe"

	"golang.org/x/sys/windows"
)

// DPAPI encrypts with the current user's logon secret (CRYPTPROTECT, user
// scope). The blob is only useful to the same Windows user on the same
// machine, so the file may sit in %LOCALAPPDATA% without being a plaintext
// secret. The Launcher, running as the same user, decrypts it with the same
// API.
type DPAPI struct{ Path string }

func (d DPAPI) Name() string { return "windows-dpapi" }

func (d DPAPI) Get() (string, error) {
	blob, err := os.ReadFile(d.Path)
	if os.IsNotExist(err) {
		return "", ErrNotFound
	}
	if err != nil {
		return "", err
	}
	if len(blob) == 0 {
		return "", ErrCorrupt
	}
	in := windows.DataBlob{Size: uint32(len(blob)), Data: &blob[0]}
	var out windows.DataBlob
	if err := windows.CryptUnprotectData(&in, nil, nil, 0, nil, 0, &out); err != nil {
		// A blob from another user or machine cannot be decrypted: treat it
		// as corrupt so LoadOrCreate replaces it.
		return "", fmt.Errorf("%w: CryptUnprotectData: %v", ErrCorrupt, err)
	}
	defer windows.LocalFree(windows.Handle(unsafe.Pointer(out.Data)))
	t := string(unsafe.Slice(out.Data, out.Size))
	if !ValidToken(t) {
		return "", ErrCorrupt
	}
	return t, nil
}

func (d DPAPI) Set(token string) error {
	if !ValidToken(token) {
		return ErrCorrupt
	}
	b := []byte(token)
	in := windows.DataBlob{Size: uint32(len(b)), Data: &b[0]}
	var out windows.DataBlob
	if err := windows.CryptProtectData(&in, nil, nil, 0, nil, 0, &out); err != nil {
		return fmt.Errorf("CryptProtectData: %w", err)
	}
	defer windows.LocalFree(windows.Handle(unsafe.Pointer(out.Data)))
	if err := os.MkdirAll(filepath.Dir(d.Path), 0o700); err != nil {
		return err
	}
	// Same temp-then-rename discipline as FileStore.
	tmp, err := os.CreateTemp(filepath.Dir(d.Path), ".token-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err := tmp.Write(unsafe.Slice(out.Data, out.Size)); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), d.Path)
}

const goos = "windows"

func osStores(l Locations) []Store {
	if l.DPAPIFile == "" {
		return nil
	}
	return []Store{DPAPI{Path: l.DPAPIFile}}
}

// dataStores: the key next to the API token, encrypted for the same person.
func dataStores(l Locations) []Store {
	if l.DPAPIFile == "" {
		return nil
	}
	return []Store{DPAPI{Path: filepath.Join(filepath.Dir(l.DPAPIFile), "node-data-key.dpapi")}}
}
