package updater

import (
	"archive/tar"
	"compress/gzip"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
)

// The files of a release are replaced one by one, each in one step, and what
// was there before is kept until the next update. The kept copy is complete
// on the disk before the first file changes, so a power cut at any moment can
// be undone.
//
// Everything below an installation's folder that a release doesn't name
// (.env, secrets, models, certificates) is never touched.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

const (
	maxFiles    = 20000
	maxUnpacked = 2 << 30
)

// private holds what belongs to an installation. A release that names one of
// these is refused, whoever signed it.
var private = []string{
	"deploy/docker/.env",
	"deploy/docker/secrets",
	"deploy/docker/dynamo-data",
	"deploy/docker/training-data",
	"deploy/docker/traefik-data",
	"deploy/docker/rpc.env",
	"deploy/docker/hub-manifest.json",
	".git",
}

func checkName(name string) error {
	if !filepath.IsLocal(name) || path.Clean(name) != name || strings.ContainsAny(name, "\\\x00\n") {
		return fmt.Errorf("the bundle has a file with a wrong name: %q", shorten(name, 80))
	}
	for _, p := range private {
		if name == p || strings.HasPrefix(name, p+"/") {
			if path.Base(name) == ".gitkeep" {
				continue
			}
			return fmt.Errorf("the bundle has a file that belongs to the installation: %s", name)
		}
	}
	return nil
}

// unpack writes the bundle's files into the folder dir, which must not exist,
// and returns their names, sorted. Only plain files are accepted.
func unpack(archive, dir string) ([]string, error) {
	file, err := os.Open(archive)
	if err != nil {
		return nil, err
	}
	defer func() { _ = file.Close() }()
	gz, err := gzip.NewReader(file)
	if err != nil {
		return nil, fmt.Errorf("the bundle can't be unpacked: %w", err)
	}
	if err := os.MkdirAll(filepath.Dir(dir), 0o755); err != nil {
		return nil, err
	}
	if err := os.Mkdir(dir, 0o755); err != nil {
		return nil, err
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		return nil, err
	}
	defer func() { _ = root.Close() }()

	var names []string
	var total int64
	for tr := tar.NewReader(gz); ; {
		h, err := tr.Next()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("the bundle can't be unpacked: %w", err)
		}
		switch h.Typeflag {
		case tar.TypeDir, tar.TypeXGlobalHeader:
			continue // folders are made for the files in them
		case tar.TypeReg:
		default:
			return nil, fmt.Errorf("the bundle has something else than files: %q", shorten(h.Name, 80))
		}
		if err := checkName(h.Name); err != nil {
			return nil, err
		}
		if total += h.Size; total > maxUnpacked || len(names) >= maxFiles {
			return nil, errors.New("the bundle is larger than it can be")
		}
		mode := fs.FileMode(0o644)
		if h.Mode&0o100 != 0 {
			mode = 0o755
		}
		if err := writeNew(root, h.Name, tr, mode); err != nil {
			return nil, err
		}
		names = append(names, h.Name)
	}
	sort.Strings(names)
	return names, nil
}

func writeNew(root *os.Root, name string, content io.Reader, mode fs.FileMode) error {
	if err := root.MkdirAll(path.Dir(name), 0o755); err != nil {
		return err
	}
	file, err := root.OpenFile(name, os.O_CREATE|os.O_EXCL|os.O_WRONLY, mode)
	if err != nil {
		return err
	}
	_, err = io.Copy(file, content)
	if err == nil {
		err = file.Chmod(mode) // whatever the umask is
	}
	if err == nil {
		err = file.Sync()
	}
	if cerr := file.Close(); err == nil {
		err = cerr
	}
	return err
}

// kept describes what is needed to put the files back.
type kept struct {
	// Saved files had another content or were removed; their copies are in
	// the folder "files".
	Saved []string `json:"saved"`
	// Created files were not there before.
	Created []string `json:"created"`
}

const keptIndex = "index.json"

// keep copies every file that switching to the new release will change or
// remove into dir. names are the new release's files, before those of the
// installed one.
func keep(live string, before, names []string, dir string) error {
	from, err := os.OpenRoot(live)
	if err != nil {
		return err
	}
	defer func() { _ = from.Close() }()
	if err := os.RemoveAll(dir); err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Join(dir, "files"), 0o700); err != nil {
		return err
	}
	to, err := os.OpenRoot(filepath.Join(dir, "files"))
	if err != nil {
		return err
	}
	defer func() { _ = to.Close() }()

	var k kept
	for _, name := range union(before, names) {
		if err := checkName(name); err != nil {
			return err
		}
		info, err := from.Lstat(name)
		switch {
		case errors.Is(err, fs.ErrNotExist):
			k.Created = append(k.Created, name)
			continue
		case err != nil:
			return err
		case !info.Mode().IsRegular():
			return fmt.Errorf("%s is not a plain file here; nothing was changed", name)
		}
		file, err := from.Open(name)
		if err != nil {
			return err
		}
		err = writeNew(to, name, file, info.Mode().Perm())
		_ = file.Close()
		if err != nil {
			return err
		}
		k.Saved = append(k.Saved, name)
	}
	raw, err := json.Marshal(k)
	if err != nil {
		return err
	}
	return writeAtomic(filepath.Join(dir, keptIndex), raw, 0o600)
}

// install puts the new release's files in place and removes those that only
// the installed release had.
func install(tree string, before, names []string, live string) error {
	from, to, err := openBoth(tree, live)
	if err != nil {
		return err
	}
	defer func() { _ = from.Close(); _ = to.Close() }()
	for _, name := range names {
		if err := replace(from, to, name); err != nil {
			return err
		}
	}
	for _, name := range minus(before, names) {
		if err := checkName(name); err != nil {
			return err
		}
		if err := to.Remove(name); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
	}
	return nil
}

// putBack undoes install, also one that stopped half way, as often as needed.
func putBack(dir, live string) error {
	raw, err := os.ReadFile(filepath.Join(dir, keptIndex))
	if err != nil {
		return fmt.Errorf("the files of the previous version are missing: %w", err)
	}
	var k kept
	if err := json.Unmarshal(raw, &k); err != nil {
		return fmt.Errorf("the files of the previous version can't be read: %w", err)
	}
	from, to, err := openBoth(filepath.Join(dir, "files"), live)
	if err != nil {
		return err
	}
	defer func() { _ = from.Close(); _ = to.Close() }()
	for _, name := range k.Saved {
		if err := replace(from, to, name); err != nil {
			return err
		}
	}
	for _, name := range k.Created {
		if err := to.Remove(name); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
	}
	return nil
}

func openBoth(tree, live string) (from, to *os.Root, err error) {
	if from, err = os.OpenRoot(tree); err != nil {
		return nil, nil, err
	}
	if to, err = os.OpenRoot(live); err != nil {
		_ = from.Close()
		return nil, nil, err
	}
	return from, to, nil
}

// replace copies one file in a single visible step: next to the old one, then
// over it. os.Root refuses a way out of the installation's folder.
func replace(from, to *os.Root, name string) error {
	src, err := from.Open(name)
	if err != nil {
		return err
	}
	defer func() { _ = src.Close() }()
	info, err := src.Stat()
	if err != nil {
		return err
	}
	next := name + ".nettrades-new"
	if err := to.Remove(next); err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	if err := writeNew(to, next, src, info.Mode().Perm()); err != nil {
		return err
	}
	return to.Rename(next, name)
}

// writeAtomic writes a file so that a reader, or the next start after a power
// cut, sees the old content or the new one and nothing between.
func writeAtomic(name string, content []byte, mode fs.FileMode) error {
	file, err := os.CreateTemp(filepath.Dir(name), ".new-*")
	if err != nil {
		return err
	}
	defer func() { _ = os.Remove(file.Name()) }()
	_, err = file.Write(content)
	if err == nil {
		err = file.Chmod(mode)
	}
	if err == nil {
		err = file.Sync()
	}
	if cerr := file.Close(); err == nil {
		err = cerr
	}
	if err == nil {
		err = os.Rename(file.Name(), name)
	}
	if err == nil {
		syncFolder(filepath.Dir(name))
	}
	return err
}

// syncFolder makes a rename last through a power cut, where that exists.
func syncFolder(dir string) {
	if d, err := os.Open(dir); err == nil {
		_ = d.Sync()
		_ = d.Close()
	}
}

func union(a, b []string) []string {
	seen := map[string]bool{}
	var all []string
	for _, list := range [][]string{a, b} {
		for _, name := range list {
			if !seen[name] {
				seen[name] = true
				all = append(all, name)
			}
		}
	}
	sort.Strings(all)
	return all
}

func minus(a, b []string) []string {
	drop := map[string]bool{}
	for _, name := range b {
		drop[name] = true
	}
	var rest []string
	for _, name := range a {
		if !drop[name] {
			rest = append(rest, name)
		}
	}
	return rest
}
