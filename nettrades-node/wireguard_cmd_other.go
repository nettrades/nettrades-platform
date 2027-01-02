//go:build !linux && !darwin

package main

import (
	"fmt"
	"io"
	"os"
)

func wireguardCmd([]string, io.Reader, io.Writer) int {
	fmt.Fprintln(os.Stderr, "wireguard: on Windows the service sets the tunnel up, through the Launcher or its API")
	return 1
}
