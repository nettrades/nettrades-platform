//go:build !windows

package store

import "os"

// privately: only the daemon's account reads and writes the file.
func privately(f *os.File) error { return f.Chmod(0o600) }
