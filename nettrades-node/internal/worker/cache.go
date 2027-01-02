// =============================================================================
// FILE: nettrades-node/internal/worker/cache.go
// PURPOSE:
//
//	Looks after the folder in which rpc-server keeps the parts of a model
//	that it got over the network (#943).
//
//	WHAT IT IS FOR. When a computer of a cluster leaves or comes back, the
//	engine starts again and gives every worker its part. With a cache
//	(rpc-server -c) it first sends only a checksum, and a worker that still has
//	that part reads it from its own disk.
//
//	WHY IT NEEDS LOOKING AFTER. rpc-server b13047
//	  - writes a part straight to its final name, and doesn't look whether all
//	    of it reached the disk;
//	  - uses a file without reading its checksum again. Half a part would make
//	    the model answer nonsense, and nobody would see why;
//	  - never deletes anything.
//	So here every part is checked before it can be used:
//	  1. Before each start of an rpc-server, Settle reads every part that isn't
//	     known to be whole, and deletes those that aren't. That covers a power
//	     cut, and an rpc-server that ended in the middle of writing.
//	  2. While it runs, Run does the same for new parts, and keeps the folder
//	     within its limit.
//	A part is known to be whole when its checksum was right AND it was flushed
//	to the disk. Its size and time are remembered in a file that only the
//	daemon can write. A part with another size or time is read again.
//
//	WHAT GOES FIRST: parts that weren't used for Unused, then, over the limit,
//	those that weren't used longest. Deleting one that is in use is harmless:
//	it is in the memory of the card by then, and next time it is sent again.
//
//	The file name is the checksum: FNV-1a, 64 bits, in 16 hex digits. It finds
//	damage. It is no protection against somebody who forges a part on purpose:
//	that is the firewall rule and the folder's owner (only rpc-server's account
//	and the daemon may write here). The daemon may be root, and rpc-server's
//	account could put a link here. So all of it goes through os.Root, which
//	never leaves the folder.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package worker

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"sync"
	"time"
)

const (
	// Unused is how long a part is kept that no model needed.
	Unused = 30 * 24 * time.Hour
	// cacheEvery is how often Run looks. At the speed of a 10 Gbit/s network
	// that is 6 GB of new parts, less than cacheReserve.
	cacheEvery = 5 * time.Second
	// settledAfter: a part that wasn't written to for this long is complete.
	settledAfter = 10 * time.Second
	// cacheReserve is the disk space that the cache leaves to everything else.
	cacheReserve = 10 << 30
	// partsIn is the folder that rpc-server makes below LLAMA_CACHE.
	partsIn = "rpc"
)

// partName is a file of rpc-server: "%016x".
var partName = regexp.MustCompile(`^[0-9a-f]{16}$`)

// Cache is that folder.
type Cache struct {
	home  *os.Root                    // LLAMA_CACHE; the parts are in its folder "rpc"
	list  string                      // the file with what is known to be whole
	limit int64                       // bytes
	free  func(string) (int64, error) // free disk space
	logf  func(string, ...any)
	now   func() time.Time

	mu    sync.Mutex
	whole map[string]stamp
}

// stamp is what a part looked like when it was whole.
type stamp struct {
	Size    int64 `json:"size"`
	ModTime int64 `json:"modified"` // nanoseconds
}

// part is a file in the folder.
type part struct {
	name string
	stamp
	used time.Time // the last time that it was read or written, as far as the system notes it
}

// CacheLimit is how much the cache may take on a worker whose cards have this
// much memory: two models that fill them, the one that runs and the one before.
func CacheLimit(procs []Proc) int64 {
	var mib int64
	for _, p := range procs {
		if p.GPU != nil {
			mib += p.GPU.VRAMTotalMiB
		}
	}
	return 2 * mib << 20
}

// OpenCache prepares the cache below home (LLAMA_CACHE). knownIn is a folder
// that only the daemon can write. free tells how much space a disk has. It is
// an error when the disk has no room for a cache that is worth having; the
// worker then runs without one.
func OpenCache(home, knownIn string, limit int64, free func(string) (int64, error), logf func(string, ...any)) (*Cache, error) {
	root, err := os.OpenRoot(home)
	if err != nil {
		return nil, fmt.Errorf("worker: the folder for the parts of models can't be used: %w", err)
	}
	c := &Cache{
		home: root, list: filepath.Join(knownIn, "rpc-cache.json"),
		limit: limit, free: free, logf: logf, now: time.Now, whole: map[string]stamp{},
	}
	ready := false
	defer func() {
		if !ready {
			c.Close()
		}
	}()
	parts, err := c.parts()
	if err != nil {
		return nil, err
	}
	var has int64
	for _, p := range parts {
		has += p.Size
	}
	left, err := free(home)
	if err != nil {
		return nil, fmt.Errorf("worker: the free space for the parts of models isn't known: %w", err)
	}
	// Half the limit is one model that fills the cards. With less room, each
	// start would only push out what the next one needs.
	if limit <= 0 || has+left-cacheReserve < limit/2 {
		return nil, errors.New("worker: the disk has no room to keep the parts of models, so each start of the cluster sends them again")
	}
	if text, err := os.ReadFile(c.list); err == nil {
		// A list that can't be read means that every part is read again.
		if json.Unmarshal(text, &c.whole) != nil {
			c.whole = map[string]stamp{}
		}
	}
	ready = true
	return c, nil
}

// Close lets go of the folder. Nothing may be called after it.
func (c *Cache) Close() error { return c.home.Close() }

// parts is what there is. Files with another name aren't rpc-server's.
func (c *Cache) parts() ([]part, error) {
	entries, err := fs.ReadDir(c.home.FS(), partsIn)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil // rpc-server makes the folder
	}
	if err != nil {
		return nil, fmt.Errorf("worker: the parts of models can't be listed: %w", err)
	}
	var out []part
	for _, e := range entries {
		info, err := e.Info()
		if err != nil || !info.Mode().IsRegular() || !partName.MatchString(e.Name()) {
			continue
		}
		p := part{name: e.Name(), stamp: stamp{info.Size(), info.ModTime().UnixNano()}, used: info.ModTime()}
		if read := lastRead(info); read.After(p.used) {
			p.used = read
		}
		out = append(out, p)
	}
	return out, nil
}

// Settle checks every part that isn't known to be whole and deletes those that
// aren't. It is called before each start of an rpc-server. Another rpc-server
// may be writing a part now: deleting that does no harm, it is only sent again.
func (c *Cache) Settle(ctx context.Context) error { return c.look(ctx, 0) }

// Run looks after the folder until ctx ends.
func (c *Cache) Run(ctx context.Context) {
	said := ""
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(cacheEvery):
		}
		text := ""
		if err := c.look(ctx, settledAfter); err != nil && ctx.Err() == nil {
			text = err.Error()
		}
		if text != "" && text != said { // not the same line every five seconds
			c.logf("WARNING: %s", text)
		}
		said = text
	}
}

// look checks the new parts that weren't written to for `settled`, and deletes
// what there is no room for.
func (c *Cache) look(ctx context.Context, settled time.Duration) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	parts, err := c.parts()
	if err != nil {
		return err
	}
	changed := false
	kept := parts[:0]
	for _, p := range parts {
		if c.whole[p.name] == p.stamp {
			kept = append(kept, p)
			continue
		}
		if c.now().Sub(time.Unix(0, p.ModTime)) < settled {
			kept = append(kept, p) // it may still be written
			continue
		}
		ok, err := c.isWhole(ctx, p.name)
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if ok {
			// Reading it here isn't a use by a model.
			if err := c.home.Chtimes(partsIn+"/"+p.name, p.used, time.Unix(0, p.ModTime)); err != nil {
				return fmt.Errorf("worker: the time of a part of a model can't be kept: %w", err)
			}
			c.whole[p.name] = p.stamp
			changed = true
			kept = append(kept, p)
			continue
		}
		c.logf("worker: the part %s of a model isn't whole, so it is deleted and sent again", p.name)
		if delErr := c.remove(p.name); delErr != nil {
			return errors.Join(err, delErr)
		}
	}
	// What is gone is forgotten, so that the list doesn't grow.
	there := map[string]bool{}
	for _, p := range kept {
		there[p.name] = true
	}
	for name := range c.whole {
		if !there[name] {
			delete(c.whole, name)
			changed = true
		}
	}
	gone, err := c.makeRoom(kept)
	if changed || gone {
		err = errors.Join(err, c.save())
	}
	return err
}

// makeRoom deletes what wasn't used for a long time, and what there is no room
// for.
func (c *Cache) makeRoom(parts []part) (bool, error) {
	var has int64
	for _, p := range parts {
		has += p.Size
	}
	limit := c.limit
	if left, err := c.free(c.home.Name()); err == nil {
		limit = min(limit, has+left-cacheReserve)
	}
	slices.SortFunc(parts, func(a, b part) int { return a.used.Compare(b.used) })
	gone := false
	for _, p := range parts {
		if has <= limit && c.now().Sub(p.used) < Unused {
			break // the others were used later
		}
		if err := c.remove(p.name); err != nil {
			return gone, err
		}
		delete(c.whole, p.name)
		has -= p.Size
		gone = true
	}
	return gone, nil
}

func (c *Cache) remove(name string) error {
	if err := c.home.Remove(partsIn + "/" + name); err != nil && !errors.Is(err, fs.ErrNotExist) {
		return fmt.Errorf("worker: a part of a model can't be deleted: %w", err)
	}
	return nil
}

// save writes the list in one step: all of it, or the one before.
func (c *Cache) save() error {
	text, err := json.Marshal(c.whole)
	if err != nil {
		return err
	}
	next := c.list + ".new"
	if err := os.WriteFile(next, text, 0o600); err != nil {
		return fmt.Errorf("worker: the list of the parts of models can't be written: %w", err)
	}
	return os.Rename(next, c.list)
}

// isWhole reads a part and compares it with its name. A whole one is flushed to
// the disk, so that it is still whole after a power cut.
func (c *Cache) isWhole(ctx context.Context, name string) (bool, error) {
	f, err := c.home.OpenFile(partsIn+"/"+name, openToFlush, 0)
	if err != nil {
		return false, err
	}
	defer f.Close()
	sum, err := fnv1a(ctx, f)
	if err != nil {
		return false, err
	}
	want, err := strconv.ParseUint(name, 16, 64)
	if err != nil || sum != want {
		return false, err
	}
	// A disk that can't take the part doesn't hold a whole one.
	if err := f.Sync(); err != nil {
		return false, fmt.Errorf("worker: a part of a model can't be written to the disk: %w", err)
	}
	return true, nil
}

// fnv1a is the checksum that rpc-server uses (fnv_hash in ggml-rpc.cpp). The
// loop is written out, because hash/fnv through io.Copy is half as fast, and a
// worker reads tens of GB.
func fnv1a(ctx context.Context, r io.Reader) (uint64, error) {
	sum := uint64(0xcbf29ce484222325)
	in := bufio.NewReaderSize(r, 1<<20)
	buf := make([]byte, 1<<20)
	for {
		if err := ctx.Err(); err != nil {
			return 0, err
		}
		n, err := in.Read(buf)
		for _, b := range buf[:n] {
			sum = (sum ^ uint64(b)) * 0x100000001b3
		}
		if err == io.EOF {
			return sum, nil
		}
		if err != nil {
			return 0, err
		}
	}
}
