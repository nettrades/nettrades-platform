//go:build windows

package models

import "golang.org/x/sys/windows"

// freeBytes is the space on dir's drive that this user can fill.
func freeBytes(dir string) (int64, error) {
	p, err := windows.UTF16PtrFromString(dir)
	if err != nil {
		return 0, err
	}
	var avail uint64
	if err := windows.GetDiskFreeSpaceEx(p, &avail, nil, nil); err != nil {
		return 0, err
	}
	return int64(min(avail, 1<<62)), nil
}

// diskFull are the errors a write gives on a full drive.
var diskFull = []error{windows.ERROR_DISK_FULL, windows.ERROR_HANDLE_DISK_FULL}
