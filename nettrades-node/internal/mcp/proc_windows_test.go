package mcp

import "golang.org/x/sys/windows"

func lives(pid int) bool {
	p, err := windows.OpenProcess(windows.SYNCHRONIZE, false, uint32(pid))
	if err != nil {
		return false
	}
	defer func() { _ = windows.CloseHandle(p) }()
	s, err := windows.WaitForSingleObject(p, 0)
	return err == nil && s == uint32(windows.WAIT_TIMEOUT)
}
