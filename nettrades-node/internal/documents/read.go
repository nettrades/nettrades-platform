// =============================================================================
// FILE: nettrades-node/internal/documents/read.go
// PURPOSE:
//
//	Turns a file that the person added into text (#647): plain text,
//	Markdown and Word; office.go reads the other office files, internal/pdf
//	PDF files. What the person doesn't see in Word (hidden text, what was
//	deleted with changes tracked) isn't read either: they couldn't check an
//	answer that comes from there. The Coordinator reads the same way
//	(nettrades-reader/reader/formats.py).
//
//	A document can be made to break the program that opens it. Everything
//	here has a limit, which counts what is really there and not what the
//	file says of itself, and nothing that a document names is opened.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package documents

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"path"
	"regexp"
	"slices"
	"strings"
	"unicode/utf16"
	"unicode/utf8"
)

const (
	MaxFile  = 50 << 20  // bytes of one document
	maxText  = 5_000_000 // bytes of its text, about 2,000 pages
	maxXML   = 32 << 20  // bytes of one part of a Word document, unpacked
	maxNodes = 1_000_000 // elements of one part
	maxDepth = 200
)

// Part is a piece of a document that a source can point to.
type Part struct {
	Page    int    `json:"page,omitempty"` // as a reader sees it; 0: it has none
	Heading string `json:"heading,omitempty"`
	Text    string `json:"text"`
}

// ErrUnreadable: this file can't be read. The text says why.
var ErrUnreadable = errors.New("this document can't be read")

func unreadable(why string) error { return fmt.Errorf("%w: %s", ErrUnreadable, why) }

// Kinds are the endings of the files that can be read.
var Kinds = []string{".txt", ".md", ".markdown", ".csv", ".json", ".log", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".pdf"}

var offices = map[string]func([]byte) ([]Part, error){
	".docx": wordFile, ".xlsx": excelFile, ".pptx": powerPointFile,
	".odt": openTextFile, ".ods": openSheetFile, ".odp": openSlidesFile,
}

// Read gives the text of a document. PDF files need the reader of a Store.
func Read(name string, file []byte) ([]Part, error) {
	return read(name, file, nil)
}

func read(name string, file []byte, pdf func([]byte) ([]Part, error)) (parts []Part, err error) {
	kind := strings.ToLower(path.Ext(name))
	switch {
	case !slices.Contains(Kinds, kind):
		return nil, unreadable("only files that end in " + strings.Join(Kinds, ", ") + " can be read")
	case len(file) > MaxFile:
		return nil, unreadable(fmt.Sprintf("it is larger than %d MB", MaxFile>>20))
	case offices[kind] != nil:
		parts, err = offices[kind](file)
	case kind == ".pdf" && pdf == nil:
		err = unreadable("PDF files can't be read here")
	case kind == ".pdf":
		parts, err = pdf(file)
	default:
		text, ok := Text(file)
		if !ok {
			err = unreadable("it isn't a text")
		} else {
			parts = []Part{{Text: text}}
			if strings.HasPrefix(kind, ".m") {
				parts = markdown(text)
			}
		}
	}
	if err != nil {
		return nil, err
	}
	left, some := maxText, false
	for i := range parts {
		if left -= len(parts[i].Text); left < 0 {
			return nil, unreadable("it has more text than 2,000 pages; split it")
		}
		some = some || strings.TrimSpace(parts[i].Text) != ""
	}
	if !some && kind == ".pdf" {
		return nil, unreadable("there is no text in it. A scan needs text recognition first (OCR), which makes a PDF that can be searched")
	}
	if !some {
		return nil, unreadable("there is no text in it")
	}
	return parts, nil
}

// Text understands UTF-8, and UTF-16 as Windows programs write it. Bytes that
// aren't UTF-8 are taken for single letters of Western Europe. false: it isn't
// a text.
func Text(b []byte) (string, bool) {
	for _, order := range []struct {
		mark      string
		high, low int
	}{{"\xff\xfe", 1, 0}, {"\xfe\xff", 0, 1}} {
		if rest, ok := bytes.CutPrefix(b, []byte(order.mark)); ok {
			units := make([]uint16, len(rest)/2)
			for i := range units {
				units[i] = uint16(rest[2*i+order.high])<<8 | uint16(rest[2*i+order.low])
			}
			return string(utf16.Decode(units)), true
		}
	}
	b = bytes.TrimPrefix(b, []byte("\xef\xbb\xbf"))
	if bytes.IndexByte(b, 0) >= 0 {
		return "", false
	}
	if utf8.Valid(b) {
		return string(b), true
	}
	letters := make([]rune, len(b))
	for i, c := range b {
		letters[i] = rune(c)
	}
	return string(letters), true
}

func heading(s string) string { return cutTo(strings.Join(strings.Fields(s), " "), 300) }

// cutTo is the beginning of s, at most n bytes, with whole letters.
func cutTo(s string, n int) string {
	if len(s) <= n {
		return s
	}
	for n > 0 && !utf8.RuneStart(s[n]) {
		n--
	}
	return s[:n]
}

var title = regexp.MustCompile(`^#{1,6}\s+(.*?)[\s#]*$`)

// markdown is in sections, each under its heading.
func markdown(text string) []Part {
	var parts []Part
	var lines []string
	head, fence := "", false
	add := func() {
		if len(lines) > 0 || head != "" {
			parts = append(parts, Part{Heading: heading(head), Text: strings.Join(lines, "\n")})
		}
		lines = nil
	}
	for line := range strings.SplitSeq(strings.ReplaceAll(text, "\r\n", "\n"), "\n") {
		if t := strings.TrimLeft(line, " \t"); strings.HasPrefix(t, "```") || strings.HasPrefix(t, "~~~") {
			fence = !fence // a "#" in there is no heading
		}
		if found := title.FindStringSubmatch(line); found != nil && !fence {
			add()
			head = found[1]
			continue
		}
		lines = append(lines, line)
	}
	add()
	return parts
}

// ─── Word ───────────────────────────────────────────────────────────────────

// element is a part of an XML file, without its namespace: files use two sets
// of namespaces, and the names are the same.
type element struct {
	name  string
	attrs map[string]string
	text  string
	in    []*element
}

func (e *element) child(names ...string) *element {
	for _, name := range names {
		if e == nil {
			return nil
		}
		i := slices.IndexFunc(e.in, func(c *element) bool { return c.name == name })
		if i < 0 {
			return nil
		}
		e = e.in[i]
	}
	return e
}

func (e *element) val() string {
	if e == nil {
		return ""
	}
	return e.attrs["val"]
}

// on: the switch is there and isn't off.
func (e *element) on() bool {
	return e != nil && !slices.Contains([]string{"0", "false", "off"}, e.val())
}

const damaged = "it is damaged or has a password"

// tree reads one part of the archive; nil: it isn't there.
func tree(archive *zip.Reader, name string) (*element, error) {
	i := slices.IndexFunc(archive.File, func(f *zip.File) bool {
		return strings.EqualFold(strings.ReplaceAll(f.Name, `\`, "/"), name)
	})
	if i < 0 {
		return nil, nil
	}
	part, err := archive.File[i].Open()
	if err != nil {
		return nil, unreadable(damaged)
	}
	defer part.Close()
	limited := &io.LimitedReader{R: part, N: maxXML + 1}
	from := xml.NewDecoder(limited)
	top := &element{}
	open := []*element{top}
	for nodes := 0; ; {
		token, err := from.Token()
		if limited.N <= 0 {
			return nil, unreadable("it is too large")
		}
		if err == io.EOF {
			return top.child(first(top)), nil
		}
		if err != nil {
			return nil, unreadable(damaged)
		}
		switch t := token.(type) {
		case xml.StartElement:
			if nodes++; nodes > maxNodes || len(open) > maxDepth {
				return nil, unreadable("it is too large")
			}
			e := &element{name: t.Name.Local}
			for _, a := range t.Attr {
				if a.Name.Local == "val" || a.Name.Local == "styleId" {
					if e.attrs == nil {
						e.attrs = map[string]string{}
					}
					e.attrs[a.Name.Local] = a.Value
				}
			}
			on := open[len(open)-1]
			on.in = append(on.in, e)
			open = append(open, e)
		case xml.EndElement:
			open = open[:len(open)-1]
		case xml.CharData:
			if on := open[len(open)-1]; on.name == "t" {
				on.text += string(t)
			}
		}
	}
}

func first(e *element) string {
	if len(e.in) == 0 {
		return ""
	}
	return e.in[0].name
}

var breaks = map[string]string{"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}

// line is the text of a paragraph, as the person sees it.
func line(paragraph *element) string {
	var out strings.Builder
	var walk func(*element)
	walk = func(e *element) {
		for _, c := range e.in {
			switch c.name {
			case "r":
				if !c.child("rPr", "vanish").on() {
					walk(c)
				}
			case "t":
				out.WriteString(c.text)
			case "p": // in a text box
				walk(c)
				out.WriteByte('\n')
			case "del", "moveFrom", "pPr", "rPr", "Fallback":
				// A drawing is there twice, the second time for old programs.
			default:
				if b, ok := breaks[c.name]; ok {
					out.WriteString(b)
				} else {
					walk(c)
				}
			}
		}
	}
	walk(paragraph)
	return out.String()
}

const between = " | " // the cells of a row

// blocks are the paragraphs and rows, in order.
func blocks(e *element, levels map[string]string, each func(isHeading bool, text string)) {
	for _, c := range e.in {
		switch c.name {
		case "p":
			level, ok := "", false
			if own := c.child("pPr", "outlineLvl"); own != nil {
				level, ok = own.val(), true
			} else if style := c.child("pPr", "pStyle"); style != nil {
				level, ok = levels[style.val()]
			}
			text := line(c)
			each(ok && level != "9" && strings.TrimSpace(text) != "", text)
		case "tbl":
			for _, row := range c.in {
				if row.name != "tr" {
					continue
				}
				var cells []string
				for _, cell := range row.in {
					if cell.name == "tc" {
						var all []string
						blocks(cell, levels, func(_ bool, text string) { all = append(all, text) })
						cells = append(cells, strings.Join(strings.Fields(strings.Join(all, " ")), " "))
					}
				}
				for len(cells) > 0 && cells[len(cells)-1] == "" {
					cells = cells[:len(cells)-1]
				}
				each(false, strings.Join(cells, between))
			}
		case "sdt", "sdtContent", "ins", "moveTo", "customXml":
			blocks(c, levels, each)
		}
	}
}

// headings are the styles that are headings, whatever language their names
// are in, with their level.
func headings(styles *element) map[string]string {
	levels, based := map[string]string{}, map[string]string{}
	if styles == nil {
		return levels
	}
	for _, s := range styles.in {
		if s.name != "style" {
			continue
		}
		if level := s.child("pPr", "outlineLvl"); level != nil {
			levels[s.attrs["styleId"]] = level.val()
		} else if on := s.child("basedOn"); on != nil {
			based[s.attrs["styleId"]] = on.val()
		}
	}
	found := map[string]string{}
	for name := range based {
		on := name
		for range 20 { // no chain is longer, and a ring ends
			next, ok := based[on]
			if !ok {
				break
			}
			on = next
		}
		if level, ok := levels[on]; ok {
			found[name] = level
		}
	}
	for name, level := range found {
		levels[name] = level
	}
	return levels
}

func wordFile(file []byte) ([]Part, error) {
	archive, err := zip.NewReader(bytes.NewReader(file), int64(len(file)))
	if err != nil {
		return nil, unreadable(damaged)
	}
	document, err := tree(archive, "word/document.xml")
	if err != nil {
		return nil, err
	}
	body := document.child("body")
	if body == nil {
		return nil, unreadable(damaged)
	}
	styles, err := tree(archive, "word/styles.xml")
	if err != nil {
		return nil, err
	}
	var parts []Part
	var lines []string
	head := ""
	add := func() {
		if len(lines) > 0 || head != "" {
			parts = append(parts, Part{Heading: heading(head), Text: strings.Join(lines, "\n")})
		}
		lines = nil
	}
	blocks(body, headings(styles), func(isHeading bool, text string) {
		if isHeading {
			add()
			head = text
		} else {
			lines = append(lines, text)
		}
	})
	add()
	notes, err := tree(archive, "word/footnotes.xml")
	if err != nil {
		return nil, err
	}
	if notes != nil {
		lines, head = nil, "Footnotes"
		for _, n := range notes.in {
			blocks(n, nil, func(_ bool, text string) { lines = append(lines, text) })
		}
		if strings.TrimSpace(strings.Join(lines, "")) != "" {
			add()
		}
	}
	return parts, nil
}
