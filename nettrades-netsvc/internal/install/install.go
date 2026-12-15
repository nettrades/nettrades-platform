// =============================================================================
// FILE: nettrades-netsvc/internal/install/install.go
// PURPOSE:
//   Copies the Node "bundle" (this daemon, llama-server and its libraries,
//   and on Windows the WireGuard DLLs) from wherever the Launcher shipped it
//   to a STABLE per-OS location before the OS service is registered:
//
//     Linux    $XDG_DATA_HOME/nettrades-node/bin  (~/.local/share/...)
//     macOS    ~/Library/Application Support/NETTRADES/node/bin
//     Windows  %ProgramFiles%\NETTRADES\Node
//
//   Why: the Launcher's own copy is not stable. An AppImage is mounted at a
//   random /tmp/.mount_* path that disappears when the Launcher exits; an
//   auto-update replaces the app directory; on Windows a service holding the
//   Launcher's exe open would block the Launcher's updater. A service must
//   point at files it owns.
//
//   Update is a swap: copy into <dir>.new, rename <dir> -> <dir>.old,
//   <dir>.new -> <dir>, delete <dir>.old. The caller stops the service first
//   (files of a running exe cannot be replaced on Windows). A VERSION file
//   records what is installed so the Launcher can offer an update.
//
//   Symlinks inside the bundle (llama.cpp's libllama.so -> libllama.so.1 ...)
//   are recreated as symlinks. A link that is absolute or points outside the
//   bundle is refused: the bundle must be self-contained.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package install

import (
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const VersionFile = "VERSION"

// BinDir returns the stable install directory for goos.
func BinDir(goos, home, xdgData, programFiles string) (string, error) {
	switch goos {
	case "windows":
		if programFiles == "" {
			return "", errors.New("ProgramFiles is not set")
		}
		return filepath.Join(programFiles, "NETTRADES", "Node"), nil
	case "darwin":
		if home == "" {
			return "", errors.New("home directory unknown")
		}
		return filepath.Join(home, "Library", "Application Support", "NETTRADES", "node", "bin"), nil
	default:
		base := xdgData
		if base == "" {
			if home == "" {
				return "", errors.New("home directory unknown")
			}
			base = filepath.Join(home, ".local", "share")
		}
		return filepath.Join(base, "nettrades-node", "bin"), nil
	}
}

// InstalledVersion reads dir/VERSION ("" if absent).
func InstalledVersion(dir string) string {
	b, err := os.ReadFile(filepath.Join(dir, VersionFile))
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(b))
}

// Bundle copies the directory src into dst atomically (see file header) and
// writes dst/VERSION. src and dst must differ.
func Bundle(src, dst, version string) error {
	src, err := filepath.Abs(src)
	if err != nil {
		return err
	}
	dst, err = filepath.Abs(dst)
	if err != nil {
		return err
	}
	if src == dst {
		return nil // already running from the stable location
	}
	if strings.HasPrefix(dst+string(filepath.Separator), src+string(filepath.Separator)) {
		return fmt.Errorf("install directory %s is inside the bundle %s", dst, src)
	}
	if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
		return err
	}
	tmp, old := dst+".new", dst+".old"
	_ = os.RemoveAll(tmp)
	_ = os.RemoveAll(old)
	if err := copyTree(src, tmp); err != nil {
		_ = os.RemoveAll(tmp)
		return err
	}
	if err := os.WriteFile(filepath.Join(tmp, VersionFile), []byte(version+"\n"), 0o644); err != nil {
		_ = os.RemoveAll(tmp)
		return err
	}
	if _, err := os.Lstat(dst); err == nil {
		if err := os.Rename(dst, old); err != nil {
			_ = os.RemoveAll(tmp)
			return fmt.Errorf("move old install aside (is the service still running?): %w", err)
		}
	}
	if err := os.Rename(tmp, dst); err != nil {
		_ = os.Rename(old, dst) // roll back
		return err
	}
	_ = os.RemoveAll(old)
	return nil
}

func copyTree(src, dst string) error {
	return filepath.Walk(src, func(p string, fi os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		rel, err := filepath.Rel(src, p)
		if err != nil {
			return err
		}
		out := filepath.Join(dst, rel)
		switch {
		case fi.Mode()&os.ModeSymlink != 0:
			target, err := os.Readlink(p)
			if err != nil {
				return err
			}
			if filepath.IsAbs(target) {
				return fmt.Errorf("bundle symlink %s -> %s is absolute", rel, target)
			}
			resolved := filepath.Join(filepath.Dir(p), target)
			if r, err := filepath.Rel(src, resolved); err != nil || r == ".." || strings.HasPrefix(r, ".."+string(filepath.Separator)) {
				return fmt.Errorf("bundle symlink %s -> %s leaves the bundle", rel, target)
			}
			return os.Symlink(target, out)
		case fi.IsDir():
			if strings.HasSuffix(fi.Name(), ".new") || strings.HasSuffix(fi.Name(), ".old") {
				return filepath.SkipDir
			}
			return os.MkdirAll(out, 0o755)
		case fi.Mode().IsRegular():
			return copyFile(p, out, fi.Mode().Perm())
		default:
			return fmt.Errorf("bundle contains a special file: %s", rel)
		}
	})
}

func copyFile(src, dst string, perm os.FileMode) error {
	in, err := os.Open(src)
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.OpenFile(dst, os.O_CREATE|os.O_EXCL|os.O_WRONLY, perm&0o755|0o600)
	if err != nil {
		return err
	}
	if _, err := io.Copy(out, in); err != nil {
		out.Close()
		return err
	}
	if err := out.Sync(); err != nil {
		out.Close()
		return err
	}
	return out.Close()
}
