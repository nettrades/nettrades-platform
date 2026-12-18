//go:build windows

package coordlink

import (
	"path/filepath"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/secrets"
)

// identityStore: a DPAPI-protected file, readable only by the same Windows
// account on the same computer.
func identityStore(dir string) secrets.Store {
	return secrets.DPAPI{Path: filepath.Join(dir, identityFile)}
}

// identityFile is the name of the stored key in the data directory.
const identityFile = "node-identity.dpapi"
