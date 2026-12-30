//go:build !windows

package mcp

import (
	"os"
	"strconv"
	"strings"
	"syscall"
)

// lives: a process that has ended and that nobody has asked for doesn't.
func lives(pid int) bool {
	if syscall.Kill(pid, 0) != nil {
		return false
	}
	b, err := os.ReadFile("/proc/" + strconv.Itoa(pid) + "/stat")
	return err != nil || !strings.Contains(string(b), ") Z ")
}
