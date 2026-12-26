package updater

import (
	"bytes"
	"crypto/ed25519"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"regexp"
	"strings"
	"time"
	"unicode"
)

// Names of a release's files. The bundle's name stands in the manifest.
const (
	ManifestName  = "coordinator-release.json"
	SignatureName = ManifestName + ".sig"

	manifestFormat = 1
	// signedPrefix makes a signature valid for this purpose only: the same
	// key also signs the Launcher's update metadata.
	signedPrefix = "nettrades-coordinator-release-v1\n"

	maxManifest = 256 << 10
	maxBundle   = 512 << 20
	maxChanges  = 20
)

// Manifest says everything about one release of the Coordinator. It is one
// signed file; what it doesn't name is not installed.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
type Manifest struct {
	Format    int       `json:"format"`
	Version   string    `json:"version"`
	Channel   string    `json:"channel"` // stable or early
	Published time.Time `json:"published"`
	// Security marks a release that repairs a security problem: it can be
	// put off for 7 days, not 30.
	Security bool `json:"security"`
	// MinFromVersion is the oldest version that can go straight to this one.
	MinFromVersion string `json:"min_from_version"`
	// DiskBytes is the space that the images and the bundle need at most.
	DiskBytes int64  `json:"disk_bytes"`
	Bundle    Bundle `json:"bundle"`
	// Images are all images of the release, name@sha256:digest.
	Images []string `json:"images"`
	// Changes says what works differently, for the administrator who decides
	// about a new major version.
	Changes []string `json:"changes,omitempty"`
}

// Bundle is the archive with the Compose files, scripts and settings.
type Bundle struct {
	Name   string `json:"name"`
	SHA256 string `json:"sha256"`
	Size   int64  `json:"size"`
}

var (
	bundleNameRE = regexp.MustCompile(`^nettrades-coordinator-[0-9A-Za-z.-]+\.tar\.gz$`)
	sha256RE     = regexp.MustCompile(`^[0-9a-f]{64}$`)
	imageRE      = regexp.MustCompile(`^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$`)
)

// ReadManifest checks the signature over the exact bytes and only then looks
// at what they say.
func ReadManifest(raw, signature []byte, publicKeyPEM string) (*Manifest, error) {
	if err := checkSignature(raw, signature, publicKeyPEM); err != nil {
		return nil, err
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	// A field this program doesn't know could be a condition for installing.
	dec.DisallowUnknownFields()
	var m Manifest
	if err := dec.Decode(&m); err != nil {
		return nil, fmt.Errorf("the release's description can't be read: %w", err)
	}
	if _, err := dec.Token(); !errors.Is(err, io.EOF) {
		return nil, errors.New("the release's description has something after its end")
	}
	return &m, m.validate()
}

func checkSignature(raw, signature []byte, publicKeyPEM string) error {
	if strings.TrimSpace(publicKeyPEM) == "" {
		return errors.New("this updater has no key to check releases with, so it installs none")
	}
	block, _ := pem.Decode([]byte(publicKeyPEM))
	if block == nil {
		return errors.New("the built-in key can't be read")
	}
	parsed, err := x509.ParsePKIXPublicKey(block.Bytes)
	if err != nil {
		return fmt.Errorf("the built-in key can't be read: %w", err)
	}
	key, ok := parsed.(ed25519.PublicKey)
	if !ok {
		return errors.New("the built-in key is not an Ed25519 key")
	}
	sig, err := base64.StdEncoding.DecodeString(strings.TrimSpace(string(signature)))
	if err != nil || len(sig) != ed25519.SignatureSize {
		return errors.New("the release's signature can't be read")
	}
	if !ed25519.Verify(key, append([]byte(signedPrefix), raw...), sig) {
		return errors.New("the release's signature is not from NETTRADES")
	}
	return nil
}

func (m *Manifest) validate() error {
	if m.Format != manifestFormat {
		return fmt.Errorf("the release needs a newer updater (format %d)", m.Format)
	}
	v, err := ParseVersion(m.Version)
	if err != nil {
		return err
	}
	from, err := ParseVersion(m.MinFromVersion)
	if err != nil {
		return fmt.Errorf("min_from_version: %w", err)
	}
	if from.Compare(v) > 0 {
		return errors.New("min_from_version is newer than the release")
	}
	if m.Channel != ChannelStable && m.Channel != ChannelEarly {
		return fmt.Errorf("unknown channel %q", shorten(m.Channel, 20))
	}
	if v.Early() && m.Channel != ChannelEarly {
		return errors.New("a version that is still being tried out can't be in the stable channel")
	}
	if m.Published.IsZero() {
		return errors.New("the release has no date")
	}
	if m.DiskBytes <= 0 {
		return errors.New("the release doesn't say how much space it needs")
	}
	if !bundleNameRE.MatchString(m.Bundle.Name) || !sha256RE.MatchString(m.Bundle.SHA256) ||
		m.Bundle.Size <= 0 || m.Bundle.Size > maxBundle {
		return errors.New("the release's bundle is not described correctly")
	}
	if len(m.Images) == 0 {
		return errors.New("the release names no images")
	}
	for _, image := range m.Images {
		if !imageRE.MatchString(image) {
			return fmt.Errorf("not an image with a digest: %q", shorten(image, 80))
		}
	}
	if len(m.Changes) > maxChanges {
		return errors.New("the release says too much about what changes")
	}
	for _, line := range m.Changes {
		if line == "" || len(line) > 500 || strings.ContainsFunc(line, unicode.IsControl) {
			return errors.New("what the release says about its changes can't be shown")
		}
	}
	return nil
}

// Has reports whether the release contains this image. A tag between name
// and digest is for people and is left out of the comparison.
func (m *Manifest) Has(image string) bool {
	want := withoutTag(image)
	for _, have := range m.Images {
		if withoutTag(have) == want {
			return true
		}
	}
	return false
}

// withoutTag turns name:tag@digest into name@digest. A colon before the last
// slash belongs to the registry's port.
func withoutTag(image string) string {
	name, digest, ok := strings.Cut(image, "@")
	if !ok {
		return image
	}
	if i := strings.LastIndex(name, ":"); i > strings.LastIndex(name, "/") {
		name = name[:i]
	}
	return name + "@" + digest
}
