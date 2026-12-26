//go:build unix

package models

import "golang.org/x/sys/unix"

// freeBytes is the space on dir's drive that this user can fill.
func freeBytes(dir string) (int64, error) {
	var s unix.Statfs_t
	if err := unix.Statfs(dir, &s); err != nil {
		return 0, err
	}
	return int64(s.Bavail) * int64(s.Bsize), nil
}

// diskFull are the errors a write gives on a full drive.
var diskFull = []error{unix.ENOSPC, unix.EDQUOT}
