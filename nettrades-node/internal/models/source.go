// =============================================================================
// FILE: nettrades-node/internal/models/source.go
// PURPOSE:
//   Where the bytes of a download come from (#617, ADR-048 decision 5).
//
//   An enrolled NODE asks its Coordinator first, so an organisation gets each
//   model from the internet once. This is decided anew for every attempt:
//     - the Coordinator has the model: from there;
//     - it doesn't, or doesn't answer: from the download's address, if there
//       is one and the organisation allows the internet;
//     - otherwise the download says what is missing.
//   A download can so begin at one place and go on at another. The SHA-256 of
//   the whole file decides in every case.
//
//   A model without a SHA-256 can't be asked for from the Coordinator.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package models

import (
	"context"
	"net/http"
	"net/url"
	"strconv"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
)

// FromCoordinator is a Job's From when its model comes from the Coordinator.
const FromCoordinator = "coordinator"

// Coordinator is what a download needs from internal/coordlink.
type Coordinator interface {
	List(ctx context.Context) ([]coordlink.Model, error)
	// File answers with the model from the byte start on, as a site does.
	File(ctx context.Context, sha256 string, start int64) (*http.Response, error)
}

// Connected reports whether there is a Coordinator to ask.
func (d *Downloader) Connected() bool { return d.Coordinator != nil }

// Offers are the models that the Coordinator has for this NODE.
func (d *Downloader) Offers(ctx context.Context) ([]coordlink.Model, error) {
	if d.Coordinator == nil {
		return nil, ErrNoCoordinator
	}
	return d.Coordinator.List(ctx)
}

// ask sends the request for the bytes from start on, and names the place.
func (d *Downloader) ask(ctx context.Context, dr Request, start int64) (*http.Response, string, error) {
	internet := dr.URL != "" && (d.Internet == nil || d.Internet())
	if d.Coordinator != nil && dr.SHA256 != "" {
		has, err := d.offered(ctx, dr.SHA256)
		switch {
		case has:
			resp, err := d.Coordinator.File(ctx, dr.SHA256, start)
			return resp, FromCoordinator, err
		case !internet && err != nil:
			return nil, FromCoordinator, err
		case !internet:
			return nil, FromCoordinator, final("the Coordinator doesn't have this model: ask your administrator for it")
		}
	}
	if !internet {
		return nil, "", final("your organisation gets models only from its Coordinator, and %w", ErrNoCoordinator)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, dr.URL, nil)
	if err != nil {
		return nil, "", final("%w", err)
	}
	if start > 0 {
		req.Header.Set("Range", "bytes="+strconv.FormatInt(start, 10)+"-")
	}
	from := ""
	if u, err := url.Parse(dr.URL); err == nil {
		from = u.Hostname()
	}
	resp, err := d.Client.Do(req)
	return resp, from, err
}

func (d *Downloader) offered(ctx context.Context, sha256 string) (bool, error) {
	list, err := d.Coordinator.List(ctx)
	for _, m := range list {
		if m.SHA256 == sha256 {
			return true, nil
		}
	}
	return false, err
}
