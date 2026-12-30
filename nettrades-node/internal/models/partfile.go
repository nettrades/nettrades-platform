// =============================================================================
// FILE: nettrades-node/internal/models/partfile.go
// PURPOSE:
//   The unfinished file of a download, on disk:
//
//     <name>.part       the bytes that have arrived
//     <name>.part.json  what they belong to: the SHA-256 of the whole file,
//                       its address and size, and how many of the bytes are
//                       known to be on the disk ("safe")
//
//   Continuing needs both. "safe" matters after a crash or a power cut: the
//   operating system may have made the file longer without having written the
//   last bytes. Every syncEvery bytes the file is flushed and "safe" moves
//   up, and continuing starts there, so a crash costs at most that much.
//
//   The digest is always taken over the whole file: what is already here is
//   read again when a download continues. The state of a digest is never
//   stored, because then nobody would notice a file that changed on the disk
//   in between.
//
//   Only a download with a pinned SHA-256 is kept. Pieces of a file nobody
//   can check are deleted when the download ends early.
//
//   Every file is opened, renamed and deleted through the models directory
//   (os.Root), which refuses a name or a link that leads out of it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package models

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"hash"
	"io"
	"net/url"
	"os"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/fileuse"
)

const (
	partSuffix = ".part"
	metaSuffix = ".part.json"
	metaMax    = 64 << 10
)

// partMeta is <name>.part.json.
type partMeta struct {
	Version int    `json:"version"`
	SHA256  string `json:"sha256"`
	// URL continues the download after a restart. An address with a query is
	// not written down: the query can carry a token. Such a download can be
	// started again, and then continues.
	URL string `json:"url,omitempty"`
	// Coordinator: the model was asked for from there only.
	Coordinator bool  `json:"coordinator,omitempty"`
	Total       int64 `json:"total_bytes"` // -1 when the server did not say
	Safe        int64 `json:"safe_bytes"`
}

func (m partMeta) request(filename string) Request {
	return Request{URL: m.URL, Filename: filename, SHA256: m.SHA256, Coordinator: m.Coordinator}
}

// readMeta reads the description of name's unfinished file.
func readMeta(root *os.Root, name string) (partMeta, bool) {
	var m partMeta
	f, err := root.Open(name + metaSuffix)
	if err != nil {
		return m, false
	}
	defer f.Close()
	if json.NewDecoder(io.LimitReader(f, metaMax)).Decode(&m) != nil {
		return partMeta{}, false
	}
	return m, m.Version == 1 && m.SHA256 != "" && m.Safe >= 0 && (m.Total < 0 || m.Safe <= m.Total)
}

// removePart deletes name's unfinished file and its description.
func removePart(root *os.Root, name string) error {
	var first error
	for _, file := range []string{name + partSuffix, name + metaSuffix} {
		err := fileuse.Retry(func() error { return root.Remove(file) })
		if err != nil && !errors.Is(err, os.ErrNotExist) && first == nil {
			first = err
		}
	}
	return first
}

// partFile is an open <name>.part: the bytes, their digest so far, and the
// description beside it.
type partFile struct {
	root   *os.Root // the models directory; the caller closes it
	name   string   // what the file is called when it is complete
	f      *os.File
	digest hash.Hash
	sync   func(*os.File) error // puts what was written on the disk
	size   int64                // written and in the digest
	saved  int64                // size at the last flush
	meta   partMeta
}

// openPart opens (or creates) the unfinished file for req. What is already
// there is kept when it belongs to the same SHA-256; the caller then reads it
// with rehash before it writes. Otherwise the file starts empty.
func openPart(root *os.Root, req Request, sync func(*os.File) error) (*partFile, error) {
	p := &partFile{root: root, name: req.Filename, digest: sha256.New(), sync: sync,
		meta: partMeta{Version: 1, SHA256: req.SHA256, URL: plainURL(req.URL), Coordinator: req.Coordinator, Total: -1}}
	have := int64(0)
	if m, ok := readMeta(root, p.name); ok && req.SHA256 != "" && m.SHA256 == req.SHA256 {
		if fi, err := root.Lstat(p.name + partSuffix); err == nil && fi.Mode().IsRegular() {
			have = min(m.Safe, fi.Size())
			p.meta.Total = m.Total
		}
	}
	f, err := root.OpenFile(p.name+partSuffix, os.O_CREATE|os.O_RDWR, 0o644)
	if err != nil {
		return nil, err
	}
	if err := f.Truncate(have); err != nil {
		f.Close()
		return nil, err
	}
	p.f, p.meta.Safe = f, have
	return p, nil
}

// plainURL is raw, or "" when it has a query, which can carry a token.
func plainURL(raw string) string {
	u, err := url.Parse(raw)
	if err != nil || u.RawQuery != "" || u.User != nil {
		return ""
	}
	return raw
}

// rehash reads the kept bytes into the digest, so that the file can continue.
func (p *partFile) rehash(ctx context.Context) error {
	if _, err := p.f.Seek(0, io.SeekStart); err != nil {
		return err
	}
	p.digest.Reset()
	p.size, p.saved = 0, p.meta.Safe
	buf := make([]byte, 1<<20)
	for p.size < p.meta.Safe {
		if err := ctx.Err(); err != nil {
			return err
		}
		k, err := p.f.Read(buf[:min(int64(len(buf)), p.meta.Safe-p.size)])
		p.digest.Write(buf[:k])
		p.size += int64(k)
		if err != nil {
			return err
		}
	}
	return nil
}

func (p *partFile) write(b []byte) error {
	if _, err := p.f.Write(b); err != nil {
		return err
	}
	p.digest.Write(b)
	p.size += int64(len(b))
	return nil
}

// restart empties the file: the server sends it from the beginning.
func (p *partFile) restart() error {
	if err := p.f.Truncate(0); err != nil {
		return err
	}
	if _, err := p.f.Seek(0, io.SeekStart); err != nil {
		return err
	}
	p.digest.Reset()
	p.size, p.saved, p.meta.Safe = 0, 0, 0
	return nil
}

// flush puts everything written so far on the disk, and then writes down how
// much that is. The order matters: the description never claims more than the
// disk has.
//
// An error means that the disk didn't take the bytes. A description that
// can't be replaced right now is no reason to end a download: it stays as it
// was, and the next flush tries again.
func (p *partFile) flush() error {
	p.saved = p.size
	if err := p.sync(p.f); err != nil {
		return err
	}
	_ = p.describe()
	return nil
}

// describe writes <name>.part.json for the bytes that are on the disk now.
func (p *partFile) describe() error {
	m := p.meta
	m.Safe = p.size
	b, err := json.Marshal(m)
	if err != nil {
		return err
	}
	next := p.name + metaSuffix + "." + newID() // Recover removes one that is left
	f, err := p.root.OpenFile(next, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	_, err = f.Write(append(b, '\n'))
	if e := f.Close(); err == nil {
		err = e
	}
	if err == nil {
		err = fileuse.Retry(func() error { return p.root.Rename(next, p.name+metaSuffix) })
	}
	if err != nil {
		_ = p.root.Remove(next)
		return err
	}
	p.meta = m
	return nil
}

func (p *partFile) sum() string { return hex.EncodeToString(p.digest.Sum(nil)) }

// finish closes the complete file and gives it its name.
func (p *partFile) finish() error {
	if err := p.sync(p.f); err != nil {
		return err
	}
	if err := p.f.Close(); err != nil {
		return err
	}
	if err := fileuse.Retry(func() error { return p.root.Rename(p.name+partSuffix, p.name) }); err != nil {
		return err
	}
	_ = p.root.Remove(p.name + metaSuffix) // Recover removes it if this fails
	return nil
}

// leave closes the file of a download that ended early: kept for later, or
// deleted. It reports whether something was kept.
func (p *partFile) leave(keep bool) bool {
	keep = keep && p.meta.SHA256 != ""
	// When it ended while the kept bytes were being read again (size below
	// Safe), the file and its description are right as they are.
	if keep && p.size > p.meta.Safe {
		_ = p.flush()
	}
	p.f.Close()
	if !keep || p.meta.Safe == 0 {
		_ = removePart(p.root, p.name)
		return false
	}
	return true
}
