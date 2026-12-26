//go:build !windows

package secrets

import "runtime"

const goos = runtime.GOOS

func osStores(l Locations) []Store {
	if l.Keychain == "macos-keychain" {
		return []Store{MacKeychain{}}
	}
	return []Store{SecretService{}}
}
