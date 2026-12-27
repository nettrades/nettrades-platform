//go:build !windows && !linux

package main

import "github.com/nettrades/nettrades-platform/nettrades-node/internal/api"

// wireGuardBackend: the daemon does not manage WireGuard on macOS yet; the API
// answers 501. It needs a helper with the rights to make a network interface.
func wireGuardBackend(func(string, ...any)) api.WireGuard { return nil }
