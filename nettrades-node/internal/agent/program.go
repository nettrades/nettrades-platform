// =============================================================================
// FILE: nettrades-node/internal/agent/program.go
// PURPOSE:
//
//	What exactly would be started for an MCP server (#646): the file behind
//	its command, with a digest of it, of its arguments and of the files that
//	they name. The person approves this digest. When one of them is different
//	later, the server isn't started until they approve it again.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package agent

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// program is what a command means on this computer.
type program struct {
	Path string // the file that is started
	// Digest is what the person approves.
	Digest string
	// Elsewhere are the arguments that name nothing on this computer, such as
	// a package or an image. When the program gets what it runs by such a
	// name, that can change without a sign of it here.
	Elsewhere []string
}

// digests remembers the digests of files, so a large one is read once.
type digests struct {
	mu  sync.Mutex
	all map[string]string
}

func (d *digests) of(path string) (string, error) {
	info, err := os.Stat(path)
	if err != nil {
		return "", err
	}
	key := fmt.Sprintf("%s\x00%d\x00%d", path, info.Size(), info.ModTime().UnixNano())
	fresh := time.Since(info.ModTime()) < 2*time.Second // it may still be written
	d.mu.Lock()
	known := d.all[key]
	d.mu.Unlock()
	if known != "" && !fresh {
		return known, nil
	}
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	sum := hex.EncodeToString(h.Sum(nil))
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.all == nil || len(d.all) > 1000 {
		d.all = map[string]string{}
	}
	d.all[key] = sum
	return sum, nil
}

// find finds the program of a command: a name that is in the PATH, or a
// complete path.
func (d *digests) find(command string, args []string, dir string) (program, error) {
	if filepath.Base(command) != command && !filepath.IsAbs(command) {
		return program{}, fmt.Errorf("%q isn't a complete path; give the whole path, or only the name of a program", command)
	}
	path, err := exec.LookPath(command)
	if err != nil {
		return program{}, fmt.Errorf("there is no program %q on this computer", command)
	}
	if path, err = filepath.Abs(path); err != nil {
		return program{}, err
	}
	// A program can work in another way when it is started by its other name,
	// so a link stays one. Where it leads counts for the digest.
	real, err := filepath.EvalSymlinks(path)
	if err != nil {
		return program{}, fmt.Errorf("there is no program %q on this computer", command)
	}
	sum, err := d.of(real)
	if err != nil {
		return program{}, fmt.Errorf("the program %q can't be read", path)
	}
	parts := []string{path, real, sum}
	elsewhere := []string{}
	for _, a := range args {
		parts = append(parts, a)
		at := a
		if !filepath.IsAbs(at) {
			at = filepath.Join(dir, at)
		}
		info, err := os.Stat(at)
		if _, number := strconv.ParseFloat(a, 64); err != nil && number != nil && a != "" && !strings.HasPrefix(a, "-") {
			elsewhere = append(elsewhere, a)
		}
		if err == nil && info.Mode().IsRegular() {
			sum, err := d.of(at)
			if err != nil {
				return program{}, fmt.Errorf("the file %q can't be read", at)
			}
			parts = append(parts, sum)
		} else {
			parts = append(parts, "")
		}
	}
	return program{Path: path, Digest: Digest(must(parts)), Elsewhere: elsewhere}, nil
}

// passedOn are the names of the environment that a server needs to run at
// all. It doesn't get the others: they can have secrets of other programs.
var passedOn = []string{"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
	"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE", "USERNAME", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "TEMP", "TMP"}

// environment is what the program at path gets. Its own folder is the last one
// of the PATH: npx, for example, needs the node beside it, and a program that
// is started from the desktop often doesn't have that folder in its PATH.
func environment(own map[string]string, path string) []string {
	var out []string
	for _, name := range passedOn {
		if v, ok := os.LookupEnv(name); ok || name == "PATH" {
			if name == "PATH" {
				v = strings.Trim(v+string(os.PathListSeparator)+filepath.Dir(path), string(os.PathListSeparator))
			}
			if _, mine := own[name]; !mine {
				out = append(out, name+"="+v)
			}
		}
	}
	for name, v := range own {
		out = append(out, name+"="+v)
	}
	slices.Sort(out)
	return out
}

// checkEnv: names that a program can have, and none that puts other code into
// it before it begins.
func checkEnv(name, value string) error {
	up := strings.ToUpper(name)
	switch {
	case name == "" || len(name) > 128 || strings.ContainsFunc(name, func(r rune) bool { return r <= ' ' || r == '=' || r > '~' }):
		return fmt.Errorf("%q can't be the name of a setting", name)
	case strings.HasPrefix(up, "LD_") || strings.HasPrefix(up, "DYLD_") || up == "NODE_OPTIONS" || up == "PYTHONSTARTUP" || up == "PATH":
		return fmt.Errorf("the setting %s changes which program runs, so it can't be given here", name)
	case strings.ContainsRune(value, 0) || len(value) > 32<<10:
		return fmt.Errorf("the value of %s can't be used", name)
	}
	return nil
}

// ErrServer: what was sent about a server isn't right. The text says why.
var ErrServer = errors.New("this program can't be added")

func checkCommand(command string, args []string) error {
	odd := func(s string) bool { return strings.ContainsRune(s, 0) || strings.ContainsAny(s, "\r\n") }
	switch {
	case strings.TrimSpace(command) == "" || len(command) > 4096 || odd(command):
		return fmt.Errorf("%w: the command is missing", ErrServer)
	case len(args) > 100 || slices.ContainsFunc(args, func(a string) bool { return len(a) > 8192 || odd(a) }):
		return fmt.Errorf("%w: the arguments can't be used", ErrServer)
	case runtime.GOOS == "windows" && slices.ContainsFunc(args, func(a string) bool { return strings.ContainsAny(a, `"%`) }):
		// A .cmd file reads these two in its own way.
		return fmt.Errorf("%w: an argument can't have \" or %% in it", ErrServer)
	}
	return nil
}
