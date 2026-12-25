//go:build windows

package fileuse

import (
	"errors"

	"golang.org/x/sys/windows"
)

// InUse reports the errors Windows gives when another program has the file
// open. Replacing an open file gives "access denied" rather than a sharing
// violation, so that counts too; for a file that really isn't ours it only
// means that the error comes a little later.
func InUse(err error) bool {
	return errors.Is(err, windows.ERROR_SHARING_VIOLATION) || errors.Is(err, windows.ERROR_LOCK_VIOLATION) ||
		errors.Is(err, windows.ERROR_ACCESS_DENIED)
}
