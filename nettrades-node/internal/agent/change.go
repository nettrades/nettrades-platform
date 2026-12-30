// =============================================================================
// FILE: nettrades-node/internal/agent/change.go
// PURPOSE:
//
//	The tool of the assistant that changes something (#645, ADR-050 decision
//	3): write_file makes a text file, or replaces what is in one.
//
//	- Only in a folder where the person allowed changes, and with the same
//	  rules as for reading (files.go).
//	- prepare makes the Change that the person sees: which file, what is in it
//	  now, and what would be in it. It is made from the call and the file, not
//	  from what the model says about it.
//	- do writes it only when the file still is as it was shown. The text of
//	  before stays beside the file until the new one is on the disk.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package agent

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"unicode"
	"unicode/utf8"
)

// maxChange is the size of a text before and after a change: what a person
// can still look through.
const maxChange = 200_000

// Change is what a call would do, as the person sees it.
type Change struct {
	Path   string `json:"path"`  // as the model knows it: reports/june.txt
	Place  string `json:"place"` // where that is on this computer
	New    bool   `json:"new"`   // there is no such file yet
	Before string `json:"before"`
	After  string `json:"after"`
	// Runs: opening a file with such a name can start it as a program.
	Runs bool `json:"runs"`

	folder Folder
	inside string
	was    []byte // the file, byte for byte
	will   []byte
}

var errChanged = errors.New("the file was changed by something else in the meantime, so it wasn't written; read it again")

var bom = []byte{0xef, 0xbb, 0xbf}

// runs are endings of files that a computer runs when they are opened.
var runs = []string{".app", ".appimage", ".bash", ".bat", ".cmd", ".com", ".command", ".cpl", ".csh", ".desktop", ".exe", ".hta", ".inf", ".jar", ".js", ".jse",
	".lnk", ".msc", ".msi", ".pif", ".pl", ".ps1", ".psm1", ".py", ".pyw", ".rb", ".reg", ".scf", ".scr", ".service", ".sh", ".url", ".vbe", ".vbs", ".ws", ".wsf", ".wsh", ".zsh"}

// goodName: a name for a new file that means the same on every computer, and
// that a person reads as it is.
func goodName(part string) bool {
	return !strings.HasSuffix(part, ".") && !strings.HasSuffix(part, " ") && !strings.HasPrefix(part, " ") &&
		!strings.ContainsAny(part, `<>:"|?*`) && !strings.ContainsFunc(part, func(r rune) bool { return !unicode.IsPrint(r) || r == utf8.RuneError })
}

func prepareWrite(folders []Folder, raw json.RawMessage) (*Change, error) {
	var a struct {
		Path    string  `json:"path"`
		Content *string `json:"content"`
	}
	if err := decode(raw, &a); err != nil {
		return nil, err
	}
	if a.Content == nil {
		return nil, errors.New("content is missing: the whole text that the file is to have")
	}
	f, inside, err := place(folders, a.Path)
	switch {
	case err != nil:
		return nil, err
	case !f.Changes:
		return nil, fmt.Errorf("the person hasn't allowed changes in the folder %q", f.Name)
	case inside == ".":
		return nil, fmt.Errorf("%q is a folder; give the name of a file in it", a.Path)
	case strings.ContainsRune(*a.Content, 0):
		return nil, errNotText
	}
	root, err := f.open()
	if err != nil {
		return nil, err
	}
	defer root.Close()
	c := &Change{Path: path.Join(f.Name, inside), Place: filepath.Join(f.Path, filepath.FromSlash(inside)), folder: f, inside: inside,
		Runs: slices.Contains(runs, strings.ToLower(path.Ext(inside)))}
	info, err := look(root, inside)
	switch {
	case err == nil && info.IsDir():
		return nil, fmt.Errorf("%q is a folder; give the name of a file in it", a.Path)
	case err == nil:
		c.Runs = c.Runs || runtime.GOOS != "windows" && info.Mode()&0o111 != 0
		if c.was, err = c.read(root); err != nil {
			return nil, err
		}
	default:
		// Not there, or something else than a file has the name.
		if up, err := look(root, path.Dir(inside)); err != nil || !up.IsDir() {
			return nil, fmt.Errorf("there is no folder %q; a file can be made only in a folder that is there", path.Join(f.Name, path.Dir(inside)))
		}
		if _, err := root.Lstat(filepath.FromSlash(inside)); !errors.Is(err, fs.ErrNotExist) || !goodName(path.Base(inside)) {
			return nil, fmt.Errorf("a file can't have the name %q here; choose another", a.Path)
		}
		c.New = true
	}
	// The ends of lines, also of the last one, and the mark at the beginning
	// stay as they are in the file. Models leave them out without a reason.
	c.After = strings.ReplaceAll(*a.Content, "\r\n", "\n")
	before := bytes.TrimPrefix(c.was, bom)
	c.Before = string(before)
	if strings.HasSuffix(c.Before, "\n") && c.After != "" && !strings.HasSuffix(c.After, "\n") {
		c.After += "\n"
	}
	c.will = []byte(c.After)
	if n := bytes.Count(before, []byte("\r\n")); n > 0 && n == bytes.Count(before, []byte("\n")) {
		c.Before = strings.ReplaceAll(c.Before, "\r\n", "\n")
		c.will = bytes.ReplaceAll(c.will, []byte("\n"), []byte("\r\n"))
	}
	if bytes.HasPrefix(c.was, bom) {
		c.will = append(slices.Clone(bom), c.will...)
	}
	if len(c.will) > maxChange {
		return nil, fmt.Errorf("the text is too long: at most %s", size(maxChange))
	}
	return c, nil
}

// nothing: the file has this text already.
func (c *Change) nothing() bool { return !c.New && bytes.Equal(c.was, c.will) }

// same: the person was shown just this.
func (c *Change) same(other *Change) bool {
	return c.Place == other.Place && c.New == other.New && bytes.Equal(c.was, other.was) && bytes.Equal(c.will, other.will)
}

// read opens the file as it will be written later, so one that can't be is
// known before the person is asked.
func (c *Change) read(root *os.Root) ([]byte, error) {
	file, err := root.OpenFile(filepath.FromSlash(c.inside), os.O_RDWR, 0)
	if err != nil {
		return nil, fmt.Errorf("%q can't be changed: this account may not, or another program has it open", c.Path)
	}
	defer file.Close()
	return content(file)
}

func content(file *os.File) ([]byte, error) {
	info, err := file.Stat()
	switch {
	case err != nil:
		return nil, errors.New("the file can't be read now")
	case !info.Mode().IsRegular():
		return nil, errNotText
	case info.Size() > maxChange:
		return nil, fmt.Errorf("the file is too large to be changed here: more than %s", size(maxChange))
	}
	b, err := io.ReadAll(io.LimitReader(file, maxChange+1))
	switch {
	case err != nil:
		return nil, errors.New("the file can't be read now")
	case bytes.IndexByte(b, 0) >= 0:
		return nil, errNotText
	case !utf8.Valid(b):
		return nil, errors.New("the file isn't saved as UTF-8; it can be read, but not changed")
	}
	return b, nil
}

// do makes the change, and says what was done.
func (c *Change) do() (string, error) {
	root, err := c.folder.open()
	if err != nil {
		return "", err
	}
	defer root.Close()
	name := filepath.FromSlash(c.inside)
	if c.New {
		// Never over a file that has come in the meantime.
		file, err := root.OpenFile(name, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o644)
		if errors.Is(err, fs.ErrExist) {
			return "", errChanged
		}
		if err != nil {
			return "", fmt.Errorf("%q can't be made: this account may not", c.Path)
		}
		err = whole(file, c.will)
		if err = errors.Join(err, file.Close()); err != nil {
			_ = root.Remove(name)
			return "", fmt.Errorf("%q can't be written, and isn't there: the disk may be full", c.Path)
		}
		return fmt.Sprintf("The file %s was made.", c.Path), nil
	}
	if _, err := look(root, c.inside); err != nil {
		return "", errChanged
	}
	file, err := root.OpenFile(name, os.O_RDWR, 0)
	if err != nil {
		return "", errChanged
	}
	defer file.Close()
	// What is read here is the very file that is written below.
	if now, err := content(file); err != nil || !bytes.Equal(now, c.was) {
		return "", errChanged
	}
	id := make([]byte, 6)
	_, _ = rand.Read(id)
	saved := filepath.Join(filepath.Dir(name), fmt.Sprintf(".%s.before-%s", filepath.Base(name), hex.EncodeToString(id)))
	keep, err := root.OpenFile(saved, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return "", fmt.Errorf("%q wasn't changed: its text of before can't be kept in that folder meanwhile", c.Path)
	}
	err = whole(keep, c.was)
	if err = errors.Join(err, keep.Close()); err != nil {
		_ = root.Remove(saved)
		return "", fmt.Errorf("%q wasn't changed: the disk may be full", c.Path)
	}
	if err := whole(file, c.will); err != nil {
		if whole(file, c.was) != nil {
			return "", fmt.Errorf("%q can't be written, and is damaged; its text of before is in the file %s beside it", c.Path, filepath.Base(saved))
		}
		_ = root.Remove(saved)
		return "", fmt.Errorf("%q can't be written, and is as it was: the disk may be full", c.Path)
	}
	_ = root.Remove(saved)
	return fmt.Sprintf("The file %s was changed.", c.Path), nil
}

// whole makes b the whole of a file, and waits until it is on the disk.
func whole(file *os.File, b []byte) error {
	if _, err := file.WriteAt(b, 0); err != nil {
		return err
	}
	if err := file.Truncate(int64(len(b))); err != nil {
		return err
	}
	return file.Sync()
}
