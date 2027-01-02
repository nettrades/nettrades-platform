//go:build !linux

package worker

import (
	"io/fs"
	"os"
	"time"
)

// openToFlush: Windows flushes only a file that may be written.
const openToFlush = os.O_RDWR

// lastRead: GPU workers run on Linux. Elsewhere the time of writing counts.
func lastRead(fs.FileInfo) time.Time { return time.Time{} }
