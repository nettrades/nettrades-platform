// =============================================================================
// FILE: nettrades-node/own_models.go
// PURPOSE:
//
//	The organisation's rule for the models that people run on their computers
//	(#616), applied by the daemon:
//	  - before a request reaches the engine, also for a model that runs;
//	  - every few seconds: a model that is no longer allowed is stopped.
//
//	The rule names files by their SHA-256. A file is read once, and again when
//	its size or its time changes; what was found is kept while the daemon
//	runs. Without a rule no file is read.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
)

// ownModelsEvery is how often the rule is compared with what runs.
const ownModelsEvery = 5 * time.Second

type fileVersion struct {
	path  string
	size  int64
	mtime int64
}

type ownModels struct {
	rule func() policy.OwnModels

	mu    sync.Mutex
	known map[fileVersion]string
	read  sync.Mutex // one file at a time: a second reader would only slow both
}

func versionOf(path string) (fileVersion, error) {
	fi, err := os.Stat(path)
	if err != nil {
		return fileVersion{}, err
	}
	return fileVersion{path, fi.Size(), fi.ModTime().UnixNano()}, nil
}

func (o *ownModels) remembered(v fileVersion) (string, bool) {
	o.mu.Lock()
	defer o.mu.Unlock()
	sum, ok := o.known[v]
	return sum, ok
}

// digest is the SHA-256 of the file.
func (o *ownModels) digest(ctx context.Context, path string) (string, error) {
	v, err := versionOf(path)
	if err != nil {
		return "", err
	}
	if sum, ok := o.remembered(v); ok {
		return sum, nil
	}
	o.read.Lock()
	defer o.read.Unlock()
	if sum, ok := o.remembered(v); ok { // read while this one waited
		return sum, nil
	}
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.CopyBuffer(h, onlyWhile{ctx, f}, make([]byte, 1<<20)); err != nil {
		return "", err
	}
	if after, err := versionOf(path); err != nil || after != v {
		return "", fmt.Errorf("the model file changed while it was read")
	}
	sum := hex.EncodeToString(h.Sum(nil))
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.known == nil {
		o.known = map[fileVersion]string{}
	}
	o.known[v] = sum
	return sum, nil
}

// onlyWhile reads until ctx ends: a model can be many gigabytes.
type onlyWhile struct {
	ctx context.Context
	r   io.Reader
}

func (o onlyWhile) Read(p []byte) (int, error) {
	if err := o.ctx.Err(); err != nil {
		return 0, err
	}
	return o.r.Read(p)
}

// allowed is engine.Config.Allowed.
func (o *ownModels) allowed(ctx context.Context, path string) error {
	rule := o.rule()
	if rule.Free() {
		return nil
	}
	sum, err := o.digest(ctx, path)
	if err != nil {
		return fmt.Errorf("the model file can't be checked against your organisation's rule: %w", err)
	}
	if !rule.Allows(sum) {
		return fmt.Errorf("%w: %s", engine.ErrNotAllowed, rule.Refusal())
	}
	return nil
}

// isAllowed is what is known without reading a file.
func (o *ownModels) isAllowed(path string) (allowed, known bool) {
	rule := o.rule()
	if rule.Free() {
		return true, true
	}
	v, err := versionOf(path)
	if err != nil {
		return false, false
	}
	sum, ok := o.remembered(v)
	return ok && rule.Allows(sum), ok
}

// enforce stops a model that isn't allowed any more, and reads the files that
// are new, so that the list of models can say which ones are allowed.
func (o *ownModels) enforce(ctx context.Context, eng *engine.Manager, logf func(string, ...any)) {
	for {
		if !o.rule().Free() {
			o.stopWhatIsNotAllowed(ctx, eng, logf)
			ms, _ := eng.Models()
			for _, m := range ms {
				if path, err := eng.ModelPath(m.Name); err == nil {
					_, _ = o.digest(ctx, path)
				}
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(ownModelsEvery):
		}
	}
}

func (o *ownModels) stopWhatIsNotAllowed(ctx context.Context, eng *engine.Manager, logf func(string, ...any)) {
	name := eng.Current()
	if name == "" {
		return
	}
	path, err := eng.ModelPath(name)
	if err == nil {
		err = o.allowed(ctx, path)
	}
	if err == nil || ctx.Err() != nil {
		return
	}
	logf("stopping %s: %v", name, err)
	if _, err := eng.Unload(ctx); err != nil {
		logf("WARNING: %s could not be stopped: %v", name, err)
	}
}
