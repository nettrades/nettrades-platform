// =============================================================================
// FILE: nettrades-node/internal/python/folder.go
// PURPOSE:
//
//	The folder of one run as the code sees it. Every name has to stay inside
//	it by the rules of the system that it runs on, and there are no links. So
//	the code has the same, closed folder on Windows, macOS and Linux, whether
//	or not the system adds rules of its own.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package python

import (
	"io/fs"
	"path/filepath"
	"runtime"
	"strings"

	"github.com/tetratelabs/wazero/experimental/sys"
	"github.com/tetratelabs/wazero/experimental/sysfs"
	stat "github.com/tetratelabs/wazero/sys"
)

// folder passes on what is inside. A method that isn't here isn't possible:
// links (Link, Symlink, Readlink) and other rights (Chmod).
type folder struct {
	sys.UnimplementedFS
	dir sys.FS
}

func folderOf(path string) folder { return folder{dir: sysfs.DirFS(path)} }

// inside reports whether a name stays in the folder. A backslash separates
// folders on Windows, and a colon names a drive or a second, hidden content.
func inside(names ...string) bool {
	for _, name := range names {
		if name == "" || name == "/" { // the folder itself
			continue
		}
		if strings.Contains(name, `\`) || runtime.GOOS == "windows" && strings.Contains(name, ":") || !filepath.IsLocal(name) {
			return false
		}
	}
	return true
}

func (f folder) OpenFile(name string, flag sys.Oflag, perm fs.FileMode) (sys.File, sys.Errno) {
	if !inside(name) {
		return nil, sys.ENOENT
	}
	return f.dir.OpenFile(name, flag, perm)
}

func (f folder) Lstat(name string) (stat.Stat_t, sys.Errno) {
	if !inside(name) {
		return stat.Stat_t{}, sys.ENOENT
	}
	return f.dir.Lstat(name)
}

func (f folder) Stat(name string) (stat.Stat_t, sys.Errno) {
	if !inside(name) {
		return stat.Stat_t{}, sys.ENOENT
	}
	return f.dir.Stat(name)
}

func (f folder) Mkdir(name string, perm fs.FileMode) sys.Errno {
	if !inside(name) {
		return sys.ENOENT
	}
	return f.dir.Mkdir(name, perm)
}

func (f folder) Rename(from, to string) sys.Errno {
	if !inside(from, to) {
		return sys.ENOENT
	}
	return f.dir.Rename(from, to)
}

func (f folder) Rmdir(name string) sys.Errno {
	if !inside(name) {
		return sys.ENOENT
	}
	return f.dir.Rmdir(name)
}

func (f folder) Unlink(name string) sys.Errno {
	if !inside(name) {
		return sys.ENOENT
	}
	return f.dir.Unlink(name)
}

func (f folder) Utimens(name string, atim, mtim int64) sys.Errno {
	if !inside(name) {
		return sys.ENOENT
	}
	return f.dir.Utimens(name, atim, mtim)
}
