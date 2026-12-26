package updater

import (
	"context"
	"fmt"
	"io"
	"os"
	"path/filepath"
)

// VerifyFolder checks the release in a folder the way an installation will: a
// maintainer runs it before publishing, an administrator before carrying a
// release into a network of its own.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
func VerifyFolder(ctx context.Context, dir string, out io.Writer) error {
	source := Folder(dir)
	offers, err := Folder(dir).Offers(ctx, ChannelStable)
	if err != nil {
		return err
	}
	m, _, _, err := fetchManifest(ctx, source, offers[0].Version, signingPublicKey)
	if err != nil {
		return err
	}
	tmp, err := os.MkdirTemp("", "nettrades-verify-")
	if err != nil {
		return err
	}
	defer func() { _ = os.RemoveAll(tmp) }()
	archive := filepath.Join(tmp, "bundle")
	if err := fetchBundle(ctx, source, m, archive); err != nil {
		return err
	}
	tree := filepath.Join(tmp, "tree")
	files, err := unpack(archive, tree)
	if err != nil {
		return err
	}
	if err := checkTree(tree, files, m.Version); err != nil {
		return err
	}
	_, err = fmt.Fprintf(out, "Version %s (%s): the signature is correct, and so are the bundle with %d files and the list of %d images.\n",
		m.Version, m.Channel, len(files), len(m.Images))
	return err
}
