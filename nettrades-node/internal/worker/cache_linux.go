package worker

import (
	"io/fs"
	"os"
	"syscall"
	"time"
)

// openToFlush is how a part is opened that is read and then flushed.
const openToFlush = os.O_RDONLY

// lastRead is when a file was read. Linux notes that once a day (relatime),
// which is enough to tell which model wasn't used longest.
func lastRead(info fs.FileInfo) time.Time {
	if st, ok := info.Sys().(*syscall.Stat_t); ok {
		return time.Unix(st.Atim.Unix())
	}
	return time.Time{}
}
