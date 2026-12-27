// =============================================================================
// FILE: nettrades-node/internal/secrets/datakey.go
// PURPOSE:
//
//	The key that encrypts what a person saves on this computer, such as
//	conversations (internal/history, #9). It is kept like the API token: in
//	the keychain of the operating system, or in a 0600 file where there is
//	none. Unlike the token it is never replaced, because what it encrypts
//	would be lost.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package secrets

import (
	"errors"
	"fmt"
	"path/filepath"
)

// DataAccount is the name of the key's entry in the keychain.
const DataAccount = "data-key"

// DataStores are the places for the key, in the order they are tried. inFile:
// the daemon runs as a service, which has no keychain, so the key is a file in
// its data directory, as its token is.
func DataStores(dataDir string, inFile bool) []Store {
	file := FileStore{Path: filepath.Join(dataDir, "data-key")}
	if inFile {
		return []Store{file}
	}
	return append(dataStores(LocationsFor(CurrentEnv(goos))), file)
}

// DataKey gives the first key that fits: 64 hexadecimal characters, the format
// of a token. create: when there is none, it is made and kept in the first
// place that takes it.
func DataKey(stores []Store, fits func(string) bool, create bool) (string, error) {
	var why []error
	for _, s := range stores {
		key, err := s.Get()
		if err == nil && fits(key) {
			return key, nil
		}
		if err == nil {
			err = errors.New("it has another key")
		}
		why = append(why, fmt.Errorf("%s: %w", s.Name(), err))
	}
	if !create {
		return "", errors.Join(why...)
	}
	key, err := NewToken()
	if err != nil {
		return "", err
	}
	for _, s := range stores {
		if err := s.Set(key); err != nil {
			why = append(why, fmt.Errorf("%s: %w", s.Name(), err))
			continue
		}
		// What can't be read back would be lost at the next start.
		if back, err := s.Get(); err == nil && back == key {
			return key, nil
		}
		why = append(why, fmt.Errorf("%s: it didn't keep the key", s.Name()))
	}
	return "", errors.Join(why...)
}
