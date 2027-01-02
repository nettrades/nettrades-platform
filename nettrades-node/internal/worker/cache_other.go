//go:build !linux

package worker

import (
	"io/fs"
	"time"
)

// lastRead: GPU workers run on Linux. Elsewhere the time of writing counts.
func lastRead(fs.FileInfo) time.Time { return time.Time{} }
