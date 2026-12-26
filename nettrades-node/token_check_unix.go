//go:build !windows

package main

import (
	"fmt"
	"os"
)

// checkTokenFile: an explicit --token-file must not be readable or writable
// by group/others and must not be a symlink. (A missing file is fine:
// LoadOrCreate creates it 0600.)
func checkTokenFile(path string) error {
	fi, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil {
		return err
	}
	if fi.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("token file %s is a symlink; refusing", path)
	}
	if fi.Mode().Perm()&0o077 != 0 {
		return fmt.Errorf("token file %s has mode %v; it must be 0600", path, fi.Mode().Perm())
	}
	return nil
}
