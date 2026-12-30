// =============================================================================
// FILE: nettrades-node/internal/agent/files.go
// PURPOSE:
//
//	The reading tools of the assistant (#645, ADR-050 decision 2): list_files,
//	read_file and search_files, in the folders that the person chose.
//
//	- Every path that the model gives begins with the name of a chosen folder,
//	  such as "reports/2026/june.txt". The model never sees where on the
//	  computer the folder is.
//	- os.Root keeps every open inside the folder. Links aren't followed at
//	  all, also not to a place inside.
//	- Names that begin with a dot are left out: settings and keys of programs
//	  are there.
//	- Nothing is written here (change.go does), and only ordinary files are
//	  opened.
//	- Every answer has a limit, and says so when there is more.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package agent

import (
	"bufio"
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf16"
	"unicode/utf8"
)

const (
	maxEntries    = 200     // of one list_files
	maxAnswer     = 12_000  // characters of one read_file, about 3,000 tokens
	maxReadable   = 8 << 20 // bytes of a file that read_file opens
	maxSearchable = 2 << 20 // bytes of a file that search_files looks into
	maxHits       = 40
	maxLine       = 300    // characters of a line in a hit
	maxLooked     = 20_000 // files of one search
	searchTime    = 10 * time.Second
)

// Tool is something the model can ask for. One that reads has run. One that
// changes something has prepare instead: the person sees the change first, and
// it is made only when they say yes (ADR-050 decision 3).
type Tool struct {
	Name        string          `json:"name"`
	Description string          `json:"description"`
	Parameters  json.RawMessage `json:"parameters"`
	run         func(ctx context.Context, folders []Folder, arguments json.RawMessage) (string, error)
	prepare     func(folders []Folder, arguments json.RawMessage) (*Change, error)
	server      *serverTool // it comes from a program that the person added (servers.go)
}

// Folder is a chosen folder. Name is what the model knows it by.
type Folder struct {
	Name string `json:"name"`
	Path string `json:"path"`
	// Changes: files in it may be changed, after asking each time.
	Changes bool `json:"changes"`
}

// Tools are the tools that there are.
var Tools = []Tool{
	{
		Name:        "list_files",
		Description: "Lists the files and folders in a folder. Without a path it lists the folders that you can look into.",
		Parameters:  json.RawMessage(`{"type":"object","properties":{"path":{"type":"string","description":"A folder, for example reports/2026"}},"additionalProperties":false}`),
		run:         listFiles,
	},
	{
		Name:        "read_file",
		Description: "Reads a text file. A long file comes in parts: the answer then says with which from_line to go on.",
		Parameters:  json.RawMessage(`{"type":"object","properties":{"path":{"type":"string","description":"The file, for example reports/2026/june.txt"},"from_line":{"type":"integer","minimum":1,"description":"The first line to read; 1 if left out"}},"required":["path"],"additionalProperties":false}`),
		run:         readFile,
	},
	{
		Name:        "search_files",
		Description: "Finds text files that have a piece of text in their name or in a line. Capitals and small letters are the same.",
		Parameters:  json.RawMessage(`{"type":"object","properties":{"text":{"type":"string","description":"The text to find, as it stands in the file"},"path":{"type":"string","description":"The folder to search in; every folder if left out"}},"required":["text"],"additionalProperties":false}`),
		run:         searchFiles,
	},
	{
		Name:        "write_file",
		Description: "Makes a text file, or replaces all of the text in one. The person sees the change first and can say no.",
		Parameters:  json.RawMessage(`{"type":"object","properties":{"path":{"type":"string","description":"The file, for example reports/2026/june.txt"},"content":{"type":"string","description":"The whole new text of the file, also the parts that stay as they are"}},"required":["path","content"],"additionalProperties":false}`),
		prepare:     prepareWrite,
	},
}

// notThere is what the model is told about a file that isn't there, that is a
// link, or that is left out: always the same, so it can't find out which.
func notThere(name string) error {
	return fmt.Errorf("there is no file or folder %q; list_files shows what there is", name)
}

func decode(raw json.RawMessage, into any) error {
	if len(bytes.TrimSpace(raw)) == 0 {
		raw = json.RawMessage("{}")
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(into); err != nil {
		return fmt.Errorf("the arguments aren't right: %w", err)
	}
	return nil
}

// place finds the chosen folder of a path, and the path inside it ("." for
// the folder itself). Every part has to be a plain name.
func place(folders []Folder, name string) (Folder, string, error) {
	clean := strings.Trim(strings.ReplaceAll(name, `\`, "/"), "/")
	first, rest, _ := strings.Cut(clean, "/")
	for _, f := range folders {
		if f.Name != first {
			continue
		}
		if rest == "" {
			return f, ".", nil
		}
		for part := range strings.SplitSeq(rest, "/") {
			if part == "" || leftOut(part) {
				return Folder{}, "", notThere(name)
			}
		}
		if !filepath.IsLocal(filepath.FromSlash(rest)) {
			return Folder{}, "", notThere(name)
		}
		return f, rest, nil
	}
	return Folder{}, "", notThere(name)
}

// leftOut: "." and ".." too.
func leftOut(name string) bool { return strings.HasPrefix(name, ".") }

// open opens the root of a folder. A folder that has become a link since it
// was chosen isn't opened.
func (f Folder) open() (*os.Root, error) {
	real, err := filepath.EvalSymlinks(f.Path)
	if err != nil || real != f.Path {
		return nil, fmt.Errorf("the folder %q can't be opened now", f.Name)
	}
	root, err := os.OpenRoot(f.Path)
	if err != nil {
		return nil, fmt.Errorf("the folder %q can't be opened now", f.Name)
	}
	return root, nil
}

// look is what a path inside a root is. No part of it may be a link.
func look(root *os.Root, inside string) (fs.FileInfo, error) {
	info, err := root.Lstat(".")
	if inside == "." || err != nil {
		return info, err
	}
	at := ""
	for part := range strings.SplitSeq(inside, "/") {
		at = path.Join(at, part)
		if info, err = root.Lstat(filepath.FromSlash(at)); err != nil {
			return nil, err
		}
		if !info.IsDir() && !info.Mode().IsRegular() {
			return nil, fs.ErrNotExist
		}
	}
	return info, nil
}

func listFiles(_ context.Context, folders []Folder, raw json.RawMessage) (string, error) {
	var a struct {
		Path string `json:"path"`
	}
	if err := decode(raw, &a); err != nil {
		return "", err
	}
	var out strings.Builder
	if strings.Trim(a.Path, `/\. `) == "" {
		for _, f := range folders {
			fmt.Fprintf(&out, "%s/\n", f.Name)
		}
		return out.String(), nil
	}
	f, inside, err := place(folders, a.Path)
	if err != nil {
		return "", err
	}
	root, err := f.open()
	if err != nil {
		return "", err
	}
	defer root.Close()
	if info, err := look(root, inside); err != nil || !info.IsDir() {
		return "", notThere(a.Path)
	}
	entries, err := fs.ReadDir(root.FS(), inside)
	if err != nil {
		return "", notThere(a.Path)
	}
	shown := 0
	for _, e := range entries {
		if leftOut(e.Name()) || (!e.IsDir() && !e.Type().IsRegular()) {
			continue
		}
		if shown == maxEntries {
			out.WriteString("There are more; search_files finds them by name.\n")
			break
		}
		shown++
		if e.IsDir() {
			fmt.Fprintf(&out, "%s/\n", e.Name())
		} else if info, err := e.Info(); err == nil {
			fmt.Fprintf(&out, "%s (%s, %s)\n", e.Name(), size(info.Size()), info.ModTime().Format(time.DateOnly))
		}
	}
	if shown == 0 {
		return "The folder is empty.", nil
	}
	return out.String(), nil
}

func size(n int64) string {
	switch {
	case n < 1000:
		return fmt.Sprintf("%d bytes", n)
	case n < 1_000_000:
		return fmt.Sprintf("%d kB", n/1000)
	}
	return fmt.Sprintf("%.1f MB", float64(n)/1e6)
}

var (
	errNotText  = errors.New("this isn't a text file, and can't be read")
	errTooLarge = errors.New("the file is too large to be read")
)

// text reads a file of at most limit bytes as text.
func text(root *os.Root, inside string, limit int64) (string, error) {
	file, err := root.Open(filepath.FromSlash(inside))
	if err != nil {
		return "", err
	}
	defer file.Close()
	// Looked at again: it may be another file than a moment ago.
	info, err := file.Stat()
	if err != nil {
		return "", err
	}
	if !info.Mode().IsRegular() {
		return "", fs.ErrNotExist
	}
	if info.Size() > limit {
		return "", fmt.Errorf("%w: more than %s", errTooLarge, size(limit))
	}
	b, err := io.ReadAll(io.LimitReader(file, limit))
	if err != nil {
		return "", err
	}
	return asText(b)
}

// asText understands UTF-8, and UTF-16 as Windows programs write it. Bytes
// that aren't UTF-8 are taken for single letters of Western Europe.
func asText(b []byte) (string, error) {
	var order binary.ByteOrder
	switch {
	case bytes.HasPrefix(b, []byte{0xff, 0xfe}):
		order = binary.LittleEndian
	case bytes.HasPrefix(b, []byte{0xfe, 0xff}):
		order = binary.BigEndian
	}
	if order != nil {
		units := make([]uint16, 0, len(b)/2)
		for i := 2; i+1 < len(b); i += 2 {
			units = append(units, order.Uint16(b[i:]))
		}
		return string(utf16.Decode(units)), nil
	}
	b = bytes.TrimPrefix(b, []byte{0xef, 0xbb, 0xbf})
	if bytes.IndexByte(b, 0) >= 0 {
		return "", errNotText
	}
	if utf8.Valid(b) {
		return string(b), nil
	}
	letters := make([]rune, len(b))
	for i, c := range b {
		letters[i] = rune(c)
	}
	return string(letters), nil
}

func readFile(_ context.Context, folders []Folder, raw json.RawMessage) (string, error) {
	var a struct {
		Path string `json:"path"`
		From int    `json:"from_line"`
	}
	if err := decode(raw, &a); err != nil {
		return "", err
	}
	f, inside, err := place(folders, a.Path)
	if err != nil {
		return "", err
	}
	root, err := f.open()
	if err != nil {
		return "", err
	}
	defer root.Close()
	info, err := look(root, inside)
	if err != nil {
		return "", notThere(a.Path)
	}
	if info.IsDir() {
		return "", fmt.Errorf("%q is a folder; list_files shows what is in it", a.Path)
	}
	all, err := text(root, inside, maxReadable)
	switch {
	case errors.Is(err, fs.ErrNotExist):
		return "", notThere(a.Path)
	case errors.Is(err, fs.ErrPermission):
		return "", fmt.Errorf("%q can't be read by this account", a.Path)
	case err != nil:
		return "", err
	}
	lines := strings.Split(strings.ReplaceAll(all, "\r\n", "\n"), "\n")
	from := max(a.From, 1)
	if from > len(lines) {
		return "", fmt.Errorf("the file has only %d lines", len(lines))
	}
	var out strings.Builder
	for n := from; n <= len(lines); n++ {
		line := cut(lines[n-1], maxAnswer)
		if out.Len() > 0 && out.Len()+len(line) > maxAnswer {
			fmt.Fprintf(&out, "[There is more: go on with from_line %d of %d.]", n, len(lines))
			break
		}
		out.WriteString(line + "\n")
	}
	return out.String(), nil
}

// cut shortens a text to n bytes, between two letters.
func cut(s string, n int) string {
	if len(s) <= n {
		return s
	}
	for n > 0 && !utf8.RuneStart(s[n]) {
		n--
	}
	return s[:n] + "…"
}

func searchFiles(ctx context.Context, folders []Folder, raw json.RawMessage) (string, error) {
	var a struct {
		Text string `json:"text"`
		Path string `json:"path"`
	}
	if err := decode(raw, &a); err != nil {
		return "", err
	}
	want := strings.ToLower(strings.TrimSpace(a.Text))
	if want == "" {
		return "", errors.New("text is empty")
	}
	type start struct {
		Folder
		inside string
	}
	var starts []start
	if strings.Trim(a.Path, `/\. `) == "" {
		for _, f := range folders {
			starts = append(starts, start{f, "."})
		}
	} else {
		f, inside, err := place(folders, a.Path)
		if err != nil {
			return "", err
		}
		starts = []start{{f, inside}}
	}
	ctx, done := context.WithTimeout(ctx, searchTime)
	defer done()
	s := search{want: want}
	for _, st := range starts {
		root, err := st.open()
		if err != nil {
			return "", err
		}
		info, err := look(root, st.inside)
		if err != nil || !info.IsDir() {
			root.Close()
			return "", notThere(a.Path)
		}
		s.in(ctx, root, st.Name, st.inside)
		root.Close()
	}
	if s.hits == 0 && s.stopped == "" {
		fmt.Fprintf(&s.out, "Nothing found. %d files were looked at.\n", s.looked)
	}
	if s.large > 0 {
		fmt.Fprintf(&s.out, "[%d files are too large to look into.]\n", s.large)
	}
	if s.stopped != "" {
		fmt.Fprintf(&s.out, "[Not everything was looked at: %s. Search in one folder, or for a longer text.]", s.stopped)
	}
	return s.out.String(), nil
}

type search struct {
	want    string
	out     strings.Builder
	hits    int
	looked  int
	large   int    // files too large to look into
	stopped string // why it ended before everything was looked at
}

// in searches a folder and everything below it.
func (s *search) in(ctx context.Context, root *os.Root, folder, inside string) {
	_ = fs.WalkDir(root.FS(), inside, func(p string, e fs.DirEntry, err error) error {
		switch {
		case s.stopped != "":
			return fs.SkipAll
		case ctx.Err() != nil:
			s.stopped = "it took too long"
			return fs.SkipAll
		case p != inside && leftOut(path.Base(p)):
			if e != nil && e.IsDir() {
				return fs.SkipDir
			}
			return nil
		case err != nil: // a folder that this account may not open
			return nil
		case !e.IsDir() && !e.Type().IsRegular():
			return nil // a link, for example
		}
		name := path.Join(folder, p)
		if p != inside && strings.Contains(strings.ToLower(path.Base(p)), s.want) {
			if e.IsDir() {
				name += "/"
			}
			s.hit(name)
		}
		if e.IsDir() {
			return nil
		}
		if s.looked++; s.looked > maxLooked {
			s.stopped = fmt.Sprintf("there are more than %d files", maxLooked)
			return fs.SkipAll
		}
		s.lines(root, p, path.Join(folder, p))
		return nil
	})
}

func (s *search) lines(root *os.Root, inside, name string) {
	content, err := text(root, inside, maxSearchable)
	if errors.Is(err, errTooLarge) {
		s.large++
	}
	if err != nil {
		return
	}
	// A quick look first; most files don't have it.
	if !strings.Contains(strings.ToLower(content), s.want) {
		return
	}
	lines := bufio.NewScanner(strings.NewReader(content))
	lines.Buffer(nil, maxSearchable+1)
	for n := 1; lines.Scan() && s.stopped == ""; n++ {
		line := lines.Text()
		at := strings.Index(strings.ToLower(line), s.want)
		if at < 0 {
			continue
		}
		s.hit(fmt.Sprintf("%s, line %d: %s", name, n, around(line, at)))
	}
}

// around is the part of a line where the text stands.
func around(line string, at int) string {
	line = strings.ToValidUTF8(line, "")
	if len(line) <= maxLine {
		return strings.TrimSpace(line)
	}
	from := min(max(at-maxLine/3, 0), len(line))
	for from > 0 && !utf8.RuneStart(line[from]) {
		from--
	}
	return "…" + cut(line[from:], maxLine)
}

func (s *search) hit(what string) {
	if s.hits++; s.hits > maxHits {
		s.stopped = fmt.Sprintf("there are more than %d places", maxHits)
		return
	}
	s.out.WriteString(what + "\n")
}
