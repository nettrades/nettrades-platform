// =============================================================================
// FILE: nettrades-node/keep_ready.go
// PURPOSE:
//
//	What internal/standby needs of this daemon to keep a model ready for the
//	organisation (#939): the engine, the models folder and the Coordinator.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package main

import (
	"context"
	"errors"
	"fmt"
	"slices"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/admission"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/answering"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/giveback"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/standby"
)

func keepReady(k *standby.Keeper, others *answering.Worker, link *coordlink.Heartbeater, eng *engine.Manager, dl *models.Downloader, own *ownModels, back *giveback.Watch, logf func(string, ...any)) {
	// Only while it may answer: the administrator and the person both agree.
	k.Want = func() string {
		if !others.Asked() || !others.Wanted() {
			return ""
		}
		return link.Status().KeepsModel
	}
	k.Free, k.Loaded, k.Logf = func() bool { return others.Free(0) }, back.Loaded, logf
	k.Digest = func(ctx context.Context, name string) (string, error) {
		path, err := eng.ModelPath(name)
		if err != nil {
			return "", err
		}
		return own.digest(ctx, path)
	}
	offered := func(ctx context.Context, sha256 string) (coordlink.Model, error) {
		list, err := dl.Offers(ctx)
		if err != nil {
			return coordlink.Model{}, err
		}
		i := slices.IndexFunc(list, func(m coordlink.Model) bool { return m.SHA256 == sha256 })
		if i < 0 {
			return coordlink.Model{}, errors.New("the Coordinator doesn't offer it any more")
		}
		return list[i], nil
	}
	k.Find = func(ctx context.Context, sha256 string) (string, bool, error) {
		for _, j := range dl.List() {
			// One that the person has paused goes on when they say so.
			if j.SHA256 == sha256 && (j.State == models.StateRunning || j.State == models.StatePaused) {
				return "", true, nil
			}
		}
		m, err := offered(ctx, sha256)
		if err != nil {
			return "", false, err
		}
		here, err := eng.Models()
		if err != nil {
			return "", false, err
		}
		for _, f := range here {
			if f.Size != m.Size {
				continue // so that not every file is read
			}
			if sum, err := k.Digest(ctx, f.Name); err != nil {
				return "", false, err
			} else if sum == sha256 {
				return f.Name, false, nil
			}
		}
		return "", false, nil
	}
	k.Fetch = func(ctx context.Context, sha256 string) error {
		m, err := offered(ctx, sha256)
		if err != nil {
			return err
		}
		logf("getting %s from the Coordinator, to keep it ready", m.Filename)
		_, err = dl.Start(ctx, models.Request{Filename: m.Filename, SHA256: sha256, Coordinator: true})
		return err
	}
	k.Load = func(ctx context.Context, name, instead string) error {
		_, done, err := back.Begin(ctx)
		if err != nil {
			return err
		}
		defer done()
		if _, err = eng.EnsureInstead(ctx, name, instead); errors.Is(err, engine.ErrTaken) {
			return standby.ErrTaken
		} else if err != nil {
			return fmt.Errorf("%s: %w", name, err)
		}
		return nil
	}
	k.NoRoom = func(err error) bool { _, refused := errors.AsType[*admission.RefusedError](err); return refused }
}
