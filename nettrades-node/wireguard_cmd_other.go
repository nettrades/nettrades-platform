//go:build !linux

package main

import (
	"fmt"
	"io"
	"os"
	"runtime"
)

func wireguardCmd([]string, io.Reader, io.Writer) int {
	if runtime.GOOS == "windows" {
		fmt.Fprintln(os.Stderr, "wireguard: on Windows the service sets the tunnel up, through the Launcher or its API")
	} else {
		fmt.Fprintln(os.Stderr, "wireguard: the NODE doesn't manage WireGuard on this system yet")
	}
	return 1
}
