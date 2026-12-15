//go:build !windows

package secrets

import "runtime"

func osStores() []Store {
	if runtime.GOOS == "darwin" {
		return []Store{MacKeychain{}}
	}
	return []Store{SecretService{}}
}
