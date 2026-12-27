//go:build windows

package store

import "os"

// privately: on Windows the access list of the data directory decides.
func privately(*os.File) error { return nil }
