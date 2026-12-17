package coordlink

import (
	"crypto/ed25519"
	"encoding/hex"
	"fmt"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/secrets"
)

// Identity is this NODE's Ed25519 key pair. The private key never leaves
// the computer: the Coordinator only ever sees the public key.
type Identity struct {
	Key ed25519.PrivateKey
	// Created: the key was made now (first start, or the stored one was
	// corrupt and replaced). A replaced key needs a new enrolment.
	Created  bool
	Replaced bool
	Backend  string
}

// LoadOrCreateIdentity loads the NODE's key from dir, or makes one. The
// stored form is the 32-byte Ed25519 seed in hex, in the same stores as the
// daemon's API token (secrets): a DPAPI-protected file on Windows, a file
// readable only by the daemon's account elsewhere.
func LoadOrCreateIdentity(dir string) (Identity, error) {
	r, err := secrets.LoadOrCreate(identityStore(dir))
	if err != nil {
		return Identity{}, fmt.Errorf("coordlink: node identity: %w", err)
	}
	seed, err := hex.DecodeString(r.Token)
	if err != nil || len(seed) != ed25519.SeedSize {
		return Identity{}, fmt.Errorf("coordlink: node identity has the wrong format")
	}
	return Identity{
		Key: ed25519.NewKeyFromSeed(seed), Created: r.Created, Replaced: r.Replaced != "", Backend: r.Backend,
	}, nil
}
