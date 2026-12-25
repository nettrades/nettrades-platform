//go:build unix

package fileuse

// InUse: Unix renames and deletes a file that another program has open.
func InUse(error) bool { return false }
