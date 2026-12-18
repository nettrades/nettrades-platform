//go:build !windows

package coordlink

import (
	"path/filepath"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/secrets"
)

// identityStore: a file readable only by the daemon's account (0600).
func identityStore(dir string) secrets.Store {
	return secrets.FileStore{Path: filepath.Join(dir, identityFile)}
}

// identityFile is the name of the stored key in the data directory.
const identityFile = "node-identity.key"
