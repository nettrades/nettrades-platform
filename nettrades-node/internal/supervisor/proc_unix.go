//go:build !windows

package supervisor

import (
	"os"
	"os/exec"
	"syscall"
)

// terminate asks the child to exit cleanly. llama-server handles SIGTERM.
func terminate(p *os.Process) error { return p.Signal(syscall.SIGTERM) }

// configureChild puts the child in its own process group so a Ctrl+C aimed at
// the daemon in a terminal is not delivered to the child behind our back; the
// supervisor stays in charge of when the child stops.
func configureChild(cmd *exec.Cmd) { cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true} }
