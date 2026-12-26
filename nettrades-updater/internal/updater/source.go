package updater

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"time"
)

// Offer is what the feed says about its newest release. It is not signed: it
// can only make an installation wait, or point at a release that then has to
// pass every check. So the share can grow without a new signature.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
type Offer struct {
	Version string `json:"version"`
	// Percent of the installations that get it now; 0 pauses the rollout.
	Percent int `json:"percent"`
}

// Source is a place with releases: the published ones, an organisation's
// copy of them, or a folder.
type Source interface {
	// Offer returns the newest release of a channel.
	Offer(ctx context.Context, channel string) (Offer, error)
	// File opens a file of one release.
	File(ctx context.Context, version, name string) (io.ReadCloser, error)
}

// NewSource returns the source for a policy's feed address.
func NewSource(feed string) (Source, error) {
	u, err := url.Parse(feed)
	if err != nil {
		return nil, errors.New("feed is not an address")
	}
	if u.Scheme == "file" {
		return Folder(u.Path), nil
	}
	return web{base: feed, client: &http.Client{
		// The computer's proxy settings and trusted certificates count.
		Transport: http.DefaultTransport,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if req.URL.Scheme != "https" || len(via) > 5 {
				return errors.New("refused redirect")
			}
			return nil
		},
	}}, nil
}

func offerName(channel string) string { return "coordinator-" + channel + ".json" }

type web struct {
	base   string
	client *http.Client
}

func (w web) Offer(ctx context.Context, channel string) (Offer, error) {
	return readOffer(w.get(ctx, "latest", "download", offerName(channel)))
}

func (w web) File(ctx context.Context, version, name string) (io.ReadCloser, error) {
	return w.get(ctx, "download", "v"+version, name)
}

func (w web) get(ctx context.Context, parts ...string) (io.ReadCloser, error) {
	address, err := url.JoinPath(w.base, parts...)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, address, nil)
	if err != nil {
		return nil, err
	}
	resp, err := w.client.Do(req)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		_ = resp.Body.Close()
		return nil, fmt.Errorf("%s: %s", address, resp.Status)
	}
	return resp.Body, nil
}

// Folder is a release copied onto this computer: the files of one release,
// or a copy of the feed with a folder for each version.
type Folder string

// Offer reads the channel's file, or takes the one release in the folder.
func (f Folder) Offer(_ context.Context, channel string) (Offer, error) {
	file, err := os.Open(filepath.Join(string(f), offerName(channel)))
	if err == nil {
		return readOffer(file, nil)
	}
	// One release alone: whoever copied it here wants this one.
	raw, err := os.ReadFile(filepath.Join(string(f), ManifestName))
	if err != nil {
		return Offer{}, fmt.Errorf("no release in %s", string(f))
	}
	var m struct {
		Version string `json:"version"`
	}
	if err := json.Unmarshal(raw, &m); err != nil {
		return Offer{}, errors.New("the release's description can't be read")
	}
	return Offer{Version: m.Version, Percent: 100}, nil
}

// File opens a file in the version's folder, or in the folder itself.
func (f Folder) File(_ context.Context, version, name string) (io.ReadCloser, error) {
	file, err := os.Open(filepath.Join(string(f), "v"+version, name))
	if errors.Is(err, os.ErrNotExist) {
		file, err = os.Open(filepath.Join(string(f), name))
	}
	return file, err
}

func readOffer(body io.ReadCloser, err error) (Offer, error) {
	if err != nil {
		return Offer{}, err
	}
	raw, err := readSmall(body, 4<<10)
	if err != nil {
		return Offer{}, err
	}
	var o Offer
	if err := json.Unmarshal(raw, &o); err != nil {
		return Offer{}, errors.New("the list of releases can't be read")
	}
	if _, err := ParseVersion(o.Version); err != nil {
		return Offer{}, err
	}
	if o.Percent < 0 || o.Percent > 100 {
		return Offer{}, errors.New("the list of releases has a wrong percentage")
	}
	return o, nil
}

func readSmall(body io.ReadCloser, limit int64) ([]byte, error) {
	defer func() { _ = body.Close() }()
	raw, err := io.ReadAll(io.LimitReader(body, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(raw)) > limit {
		return nil, errors.New("the file is larger than it can be")
	}
	return raw, nil
}

// fetchManifest gets a release's description and checks its signature.
func fetchManifest(ctx context.Context, s Source, version, key string) (m *Manifest, raw, sig []byte, err error) {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	for name, into := range map[string]*[]byte{ManifestName: &raw, SignatureName: &sig} {
		body, err := s.File(ctx, version, name)
		if err != nil {
			return nil, nil, nil, err
		}
		if *into, err = readSmall(body, maxManifest); err != nil {
			return nil, nil, nil, err
		}
	}
	if m, err = ReadManifest(raw, sig, key); err != nil {
		return nil, nil, nil, err
	}
	if m.Version != version {
		return nil, nil, nil, fmt.Errorf("asked for version %s and got %s", version, m.Version)
	}
	return m, raw, sig, nil
}

// fetchBundle stores the bundle at path once its size and checksum are right.
func fetchBundle(ctx context.Context, s Source, m *Manifest, path string) error {
	ctx, cancel := context.WithTimeout(ctx, 30*time.Minute)
	defer cancel()
	body, err := s.File(ctx, m.Version, m.Bundle.Name)
	if err != nil {
		return err
	}
	defer func() { _ = body.Close() }()
	file, err := os.OpenFile(path, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	sum := sha256.New()
	n, err := io.Copy(io.MultiWriter(file, sum), io.LimitReader(body, m.Bundle.Size+1))
	if cerr := file.Close(); err == nil {
		err = cerr
	}
	if err == nil && (n != m.Bundle.Size || hex.EncodeToString(sum.Sum(nil)) != m.Bundle.SHA256) {
		err = errors.New("the bundle is not the one that was signed")
	}
	if err != nil {
		_ = os.Remove(path)
	}
	return err
}
