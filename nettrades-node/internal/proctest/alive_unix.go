//go:build !windows

// Package proctest answers "is this PID still running?" for tests that must
// prove no llama-server process is left behind. It is a real check on every
// OS (the earlier Windows stub returned true unconditionally).
package proctest

import (
	"os"
	"syscall"
)

// Alive reports whether pid is a running (not zombie) process.
func Alive(pid int) bool {
	if pid <= 0 {
		return false
	}
	p, err := os.FindProcess(pid)
	if err != nil {
		return false
	}
	if p.Signal(syscall.Signal(0)) != nil {
		return false
	}
	// A reaped-but-listed zombie still answers signal 0 on Linux.
	if b, err := os.ReadFile("/proc/" + itoa(pid) + "/stat"); err == nil {
		s := string(b)
		for i := len(s) - 1; i >= 0; i-- {
			if s[i] == ')' {
				return !(len(s) > i+2 && s[i+2] == 'Z')
			}
		}
	}
	return true
}

func itoa(n int) string {
	if n == 0 {
		return "0"
	}
	var b [20]byte
	i := len(b)
	for n > 0 {
		i--
		b[i] = byte('0' + n%10)
		n /= 10
	}
	return string(b[i:])
}
