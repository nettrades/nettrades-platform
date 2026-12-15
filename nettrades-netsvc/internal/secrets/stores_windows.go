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

func DefaultDPAPIPath() (string, error) {
	base := os.Getenv("LOCALAPPDATA")
	if base == "" {
		return "", fmt.Errorf("LOCALAPPDATA is not set")
	}
	return filepath.Join(base, "NETTRADES", "node-token.dpapi"), nil
}

func (d DPAPI) Get() (string, error) {
	blob, err := os.ReadFile(d.Path)
	if os.IsNotExist(err) {
		return "", ErrNotFound
	}
	if err != nil {
		return "", err
	}
	if len(blob) == 0 {
		return "", ErrNotFound
	}
	in := windows.DataBlob{Size: uint32(len(blob)), Data: &blob[0]}
	var out windows.DataBlob
	if err := windows.CryptUnprotectData(&in, nil, nil, 0, nil, 0, &out); err != nil {
		return "", fmt.Errorf("CryptUnprotectData: %w", err)
	}
	defer windows.LocalFree(windows.Handle(unsafe.Pointer(out.Data)))
	return string(unsafe.Slice(out.Data, out.Size)), nil
}

func (d DPAPI) Set(token string) error {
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
	return os.WriteFile(d.Path, unsafe.Slice(out.Data, out.Size), 0o600)
}

func osStores() []Store {
	p, err := DefaultDPAPIPath()
	if err != nil {
		return nil
	}
	return []Store{DPAPI{Path: p}}
}
