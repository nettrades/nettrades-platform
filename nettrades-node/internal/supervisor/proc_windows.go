//go:build windows

package supervisor

import (
	"os"
	"os/exec"
	"syscall"
)

// terminate: Windows has no SIGTERM for a child without a console. Kill is the
// only reliable stop; llama-server holds no state that needs a clean shutdown
// beyond what the OS reclaims.
func terminate(p *os.Process) error { return p.Kill() }

// configureChild hides the console window (CREATE_NO_WINDOW) so the Launcher
// user never sees a black box.
func configureChild(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x08000000, HideWindow: true}
}
