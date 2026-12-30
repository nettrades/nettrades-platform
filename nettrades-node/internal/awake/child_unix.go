//go:build !windows

// =============================================================================
// FILE: nettrades-node/internal/awake/child_unix.go
// PURPOSE:
//
//	Linux and macOS have a program that keeps the computer awake for as long as
//	another one runs. That one is `cat` here, which waits for the end of its
//	input: this program holds the other end, so both are gone when the NODE is.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package awake

import (
	"bytes"
	"errors"
	"fmt"
	"os/exec"
	"strings"
	"time"
)

// refusedWithin: a program that may not keep the computer awake says so and
// ends at once.
const refusedWithin = 500 * time.Millisecond

// holdWith starts name, which has to run `cat` last.
func holdWith(name string, args ...string) (func(), error) {
	cmd := exec.Command(name, args...)
	in, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	var why bytes.Buffer
	cmd.Stderr = &why
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	ended := make(chan error, 1)
	go func() { ended <- cmd.Wait() }()
	select {
	case err := <-ended:
		if said, _, _ := strings.Cut(strings.TrimSpace(why.String()), "\n"); said != "" {
			return nil, errors.New(said)
		}
		return nil, fmt.Errorf("%s ended: %v", name, err)
	case <-time.After(refusedWithin):
	}
	return func() {
		in.Close()
		select {
		case <-ended:
		case <-time.After(2 * time.Second):
			cmd.Process.Kill()
			<-ended
		}
	}, nil
}
