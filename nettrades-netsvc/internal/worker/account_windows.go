//go:build windows

package worker

import "os/exec"

// AccountFor: on Windows rpc-server runs under the daemon's own account
// (the service account); there is nothing to switch.
func AccountFor(string) (func(*exec.Cmd), error) { return nil, nil }
