// =============================================================================
// FILE: nettrades-node/internal/documents/office.go
// PURPOSE:
//
//	The text of spreadsheets, presentations and OpenDocument files (#647).
//	Like Word files they are ZIP archives of XML; read.go says how they are
//	opened. The parts are the ones that the Coordinator gives
//	(nettrades-reader/reader/formats.py): a sheet or a slide with its number
//	and its name or title, and a text in sections under their headings.
//
//	No formula is computed: a cell has the value that the program saved.
//	What the person doesn't see isn't read: hidden sheets, rows, slides and
//	shapes, remarks, and what was deleted with changes tracked.
//
//	THE LIMITS count over the whole document, because a small file can name
//	the same text or the same slide a million times.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package documents

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"io"
	"math"
	"path"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

const (
	maxSheet   = 200 << 20 // bytes of one sheet, unpacked: it is read row by row
	maxBytes   = 400 << 20 // of all parts together, unpacked
	maxToken   = 16 << 20  // of one text, or one element with its attributes
	maxRow     = 100_000   // elements of one row of a sheet
	maxCells   = 2_000_000
	maxColumns = 500
	maxSlides  = 5_000
	maxAll     = 4_000_000 // elements of all parts together, without the rows of sheets
)

const (
	tooLarge = "it is too large; split it"
	tooLong  = "it has more text than 2,000 pages; split it"
)

// office is an opened document, with what is left of its limits.
type office struct {
	files map[string]*zip.File
	bytes int64
	nodes int
	text  int
	cells int
}

func openOffice(file []byte) (*office, error) {
	archive, err := zip.NewReader(bytes.NewReader(file), int64(len(file)))
	if err != nil {
		return nil, unreadable(damaged)
	}
	o := &office{files: map[string]*zip.File{}, bytes: maxBytes, nodes: maxAll, text: maxText, cells: maxCells}
	for _, f := range archive.File {
		// Some programs write "xl\sharedstrings.xml".
		o.files[strings.ToLower(strings.ReplaceAll(f.Name, `\`, "/"))] = f
	}
	return o, nil
}

// take counts text that goes into the result.
func (o *office) take(text string) error {
	if o.text -= len(text) + 1; o.text < 0 {
		return unreadable(tooLong)
	}
	return nil
}

// tree reads a part; nil: it isn't there. The text between the elements of a
// paragraph is in elements with the name "".
func (o *office) tree(name string) (*element, error) { return o.parse(name, maxXML, nil) }

// counted reads a part and stops at the first limit that it meets.
type counted struct {
	from        io.Reader
	part, token int64
	all         *int64
	over        bool
}

func (c *counted) Read(to []byte) (int, error) {
	if c.part < 0 || c.token < 0 || *c.all < 0 {
		c.over = true
		return 0, io.ErrUnexpectedEOF
	}
	n, err := c.from.Read(to)
	c.part, c.token, *c.all = c.part-int64(n), c.token-int64(n), *c.all-int64(n)
	return n, err
}

// parse is tree. With each, an element "row" is given to it when it ends, and
// isn't kept.
func (o *office) parse(name string, most int64, each func(*element) error) (*element, error) {
	stored := o.files[strings.ToLower(name)]
	if stored == nil {
		return nil, nil
	}
	part, err := stored.Open()
	if err != nil {
		return nil, unreadable(damaged)
	}
	defer part.Close()
	limited := &counted{from: part, part: most, token: maxToken, all: &o.bytes}
	from := xml.NewDecoder(limited)
	open := []*element{{}}
	texts, rows := 0, 0 // how many open elements hold text, or are rows
	left := maxRow
	for {
		token, err := from.Token()
		limited.token = maxToken
		if limited.over {
			return nil, unreadable(tooLarge)
		}
		if err == io.EOF {
			if len(open[0].in) == 0 {
				return nil, unreadable(damaged)
			}
			return open[0].in[0], nil
		}
		if err != nil {
			return nil, unreadable(damaged)
		}
		on := open[len(open)-1]
		switch t := token.(type) {
		case xml.StartElement:
			if each != nil && t.Name.Local == "row" {
				rows++
			}
			if rows == 0 {
				o.nodes--
			} else {
				left--
			}
			if o.nodes < 0 || left < 0 || len(open) > maxDepth {
				return nil, unreadable(tooLarge)
			}
			e := &element{name: t.Name.Local}
			for _, a := range t.Attr {
				// "id" is there twice: the number of a slide, and with a
				// namespace what it is stored as.
				if a.Name.Local == "id" && a.Name.Space == "" || a.Name.Space == "xmlns" {
					continue
				}
				if e.attrs == nil {
					e.attrs = make(map[string]string, len(t.Attr))
				}
				e.attrs[a.Name.Local] = a.Value
			}
			on.in = append(on.in, e)
			open = append(open, e)
			if holdsText(e.name) {
				texts++
			}
		case xml.EndElement:
			open = open[:len(open)-1]
			if holdsText(on.name) {
				texts--
			}
			if each != nil && on.name == "row" {
				rows--
				if err := each(on); err != nil {
					return nil, err
				}
				open[len(open)-1].in = nil
				left = maxRow
			}
		case xml.CharData:
			if texts > 0 {
				if rows == 0 {
					o.nodes--
				} else {
					left--
				}
				on.in = append(on.in, &element{text: string(t)})
			}
		}
	}
}

// holdsText: a string or value of a cell and a run of a slide; a paragraph and
// a heading of OpenDocument.
func holdsText(name string) bool {
	return name == "t" || name == "v" || name == "p" || name == "h"
}

// all is the text in an element, without the phonetic help of a string.
func (e *element) all() string {
	if e == nil {
		return ""
	}
	var out strings.Builder
	var walk func(*element)
	walk = func(e *element) {
		out.WriteString(e.text)
		for _, c := range e.in {
			if c.name != "rPh" {
				walk(c)
			}
		}
	}
	walk(e)
	return out.String()
}

func (e *element) inside(names ...string) []*element {
	if e = e.child(names...); e == nil {
		return nil
	}
	return e.in
}

// related is what a part names by an ID: the names of other parts.
func (o *office) related(name string) (map[string]string, error) {
	folder, own := path.Split(name)
	links, err := o.tree(folder + "_rels/" + own + ".rels")
	if err != nil || links == nil {
		return nil, err
	}
	found := map[string]string{}
	for _, l := range links.in {
		if l.attrs["TargetMode"] == "External" {
			continue // no address in a file is opened
		}
		target := l.attrs["Target"]
		if !strings.HasPrefix(target, "/") {
			target = folder + target
		}
		found[l.attrs["Id"]] = strings.TrimPrefix(path.Clean(target), "/")
	}
	return found, nil
}

// row is a line of a table, without the empty cells at its end.
func row(cells []string) string {
	for i, c := range cells {
		cells[i] = strings.Join(strings.Fields(c), " ")
	}
	for len(cells) > 0 && cells[len(cells)-1] == "" {
		cells = cells[:len(cells)-1]
	}
	return strings.Join(cells, between)
}

// ─── Excel ──────────────────────────────────────────────────────────────────

var (
	dateStyles = []string{"14", "15", "16", "17", "22", "27", "30", "36", "50", "57"}
	// What is quoted or in brackets in a format is text and colours.
	notAFormat = regexp.MustCompile(`"[^"]*"|\[[^\]]*\]|\\.`)
	aDate      = regexp.MustCompile(`(?i)[yd]`)
)

// dates says for each style of a cell whether its number is a date.
func (o *office) dates() ([]bool, error) {
	styles, err := o.tree("xl/styles.xml")
	if err != nil || styles == nil {
		return nil, err
	}
	own := map[string]bool{}
	for _, f := range styles.inside("numFmts") {
		own[f.attrs["numFmtId"]] = aDate.MatchString(notAFormat.ReplaceAllString(f.attrs["formatCode"], ""))
	}
	var out []bool
	for _, x := range styles.inside("cellXfs") {
		number := x.attrs["numFmtId"]
		is, known := own[number]
		out = append(out, is || !known && slices.Contains(dateStyles, number))
	}
	return out, nil
}

// day is the date that a number stands for: the days since a beginning.
func day(value string, since time.Time) string {
	days, err := strconv.ParseFloat(value, 64)
	if err != nil || math.IsNaN(days) || days < 0 || days > 2_958_466 { // the year 9999
		return value
	}
	whole := math.Floor(days)
	at := since.AddDate(0, 0, int(whole)).Add(time.Duration(math.Round((days-whole)*86400)) * time.Second)
	return strings.TrimSuffix(at.Format("2006-01-02 15:04:05"), " 00:00:00")
}

// column is the place that "C2" names, from 0; -1: it names none.
func column(reference string) int {
	number := 0
	for _, c := range []byte(reference) {
		if c < 'A' || c > 'Z' || number > maxColumns {
			break
		}
		number = number*26 + int(c-'A') + 1
	}
	return number - 1
}

func excelFile(file []byte) ([]Part, error) {
	o, err := openOffice(file)
	if err != nil {
		return nil, err
	}
	book, err := o.tree("xl/workbook.xml")
	if err != nil {
		return nil, err
	}
	if book == nil {
		return nil, unreadable(damaged)
	}
	shared, err := o.tree("xl/sharedStrings.xml")
	if err != nil {
		return nil, err
	}
	var texts []string
	if shared != nil {
		for _, s := range shared.in {
			texts = append(texts, s.all())
		}
	}
	dates, err := o.dates()
	if err != nil {
		return nil, err
	}
	since := time.Date(1899, 12, 30, 0, 0, 0, 0, time.UTC)
	if p := book.child("workbookPr"); p != nil && (p.attrs["date1904"] == "1" || p.attrs["date1904"] == "true") {
		since = time.Date(1904, 1, 1, 0, 0, 0, 0, time.UTC)
	}
	value := func(cell *element) string {
		if cell.attrs["t"] == "inlineStr" {
			return cell.child("is").all()
		}
		text := cell.child("v").all()
		switch kind := cell.attrs["t"]; kind {
		case "s":
			if n, err := strconv.Atoi(text); err == nil && n >= 0 && n < len(texts) {
				return texts[n]
			}
			return ""
		case "b":
			if text == "1" {
				return "TRUE"
			}
			return "FALSE"
		case "", "n":
			if n, err := strconv.Atoi(cell.attrs["s"]); err == nil && n >= 0 && n < len(dates) && dates[n] {
				return day(text, since)
			}
		}
		return text
	}
	stored, err := o.related("xl/workbook.xml")
	if err != nil {
		return nil, err
	}
	var parts []Part
	for i, sheet := range book.inside("sheets") {
		if state := sheet.attrs["state"]; state != "" && state != "visible" {
			continue
		}
		var rows []string
		_, err := o.parse(stored[sheet.attrs["id"]], maxSheet, func(r *element) error {
			var cells []string
			for _, c := range r.in {
				at := len(cells)
				if where := c.attrs["r"]; where != "" {
					at = column(where)
				}
				if at < 0 || at >= maxColumns {
					continue
				}
				for len(cells) <= at {
					cells = append(cells, "")
				}
				cells[at] = value(c)
				if err := o.take(cells[at]); err != nil {
					return err
				}
			}
			if o.cells -= len(cells); o.cells < 0 {
				return unreadable(tooLarge)
			}
			hidden := r.attrs["hidden"] == "1" || r.attrs["hidden"] == "true"
			if text := row(cells); text != "" && !hidden {
				rows = append(rows, text)
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
		if len(rows) > 0 {
			parts = append(parts, Part{Page: i + 1, Heading: heading(sheet.attrs["name"]), Text: strings.Join(rows, "\n")})
		}
	}
	return parts, nil
}

// ─── PowerPoint ─────────────────────────────────────────────────────────────

// runs is the text of a shape or a cell of a slide, a line for each paragraph.
func runs(body *element) string {
	var lines []string
	var walk func(*element)
	walk = func(e *element) {
		for _, c := range e.in {
			if c.name != "p" {
				walk(c)
				continue
			}
			var line strings.Builder
			for _, r := range c.in {
				switch r.name {
				case "r", "fld":
					line.WriteString(r.child("t").all())
				case "br":
					line.WriteByte('\n')
				}
			}
			lines = append(lines, line.String())
		}
	}
	walk(body)
	return strings.Join(lines, "\n")
}

// shapes gives what each shape is for and its text, in the order of the file.
func shapes(in []*element, each func(kind, text string)) {
	for _, s := range in {
		switch s.name {
		case "sp":
			if looks := s.child("nvSpPr", "cNvPr"); looks != nil && (looks.attrs["hidden"] == "1" || looks.attrs["hidden"] == "true") {
				continue
			}
			body := s.child("txBody")
			if body == nil {
				continue
			}
			kind := ""
			if place := s.child("nvSpPr", "nvPr", "ph"); place != nil {
				if kind = place.attrs["type"]; kind == "" {
					kind = "body"
				}
			}
			each(kind, runs(body))
		case "graphicFrame":
			if table := s.child("graphic", "graphicData", "tbl"); table != nil {
				var rows []string
				for _, r := range table.in {
					if r.name != "tr" {
						continue // how the table looks
					}
					var cells []string
					for _, c := range r.in {
						if c.name == "tc" {
							cells = append(cells, runs(c))
						}
					}
					rows = append(rows, row(cells))
				}
				each("", strings.Join(rows, "\n"))
			}
		case "grpSp", "AlternateContent", "Choice":
			shapes(s.in, each)
		}
	}
}

func powerPointFile(file []byte) ([]Part, error) {
	o, err := openOffice(file)
	if err != nil {
		return nil, err
	}
	show, err := o.tree("ppt/presentation.xml")
	if err != nil {
		return nil, err
	}
	if show == nil {
		return nil, unreadable(damaged)
	}
	stored, err := o.related("ppt/presentation.xml")
	if err != nil {
		return nil, err
	}
	var parts []Part
	for i, entry := range show.inside("sldIdLst") {
		if i >= maxSlides {
			return nil, unreadable(tooLarge)
		}
		name := stored[entry.attrs["id"]]
		slide, err := o.tree(name)
		if err != nil {
			return nil, err
		}
		if slide == nil || slide.attrs["show"] == "0" || slide.attrs["show"] == "false" {
			continue
		}
		title, texts := "", []string(nil)
		add := func(text string) {
			if strings.TrimSpace(text) != "" {
				texts = append(texts, text)
			}
		}
		shapes(slide.inside("cSld", "spTree"), func(kind, text string) {
			switch {
			case (kind == "title" || kind == "ctrTitle") && title == "":
				title = text
			case kind != "sldNum" && kind != "dt" && kind != "ftr":
				add(text)
			}
		})
		links, err := o.related(name)
		if err != nil {
			return nil, err
		}
		for _, other := range links {
			if !strings.HasPrefix(strings.ToLower(other), "ppt/notesslides/") {
				continue
			}
			notes, err := o.tree(other)
			if err != nil {
				return nil, err
			}
			shapes(notes.inside("cSld", "spTree"), func(kind, text string) {
				if kind == "body" {
					add(text)
				}
			})
		}
		text := strings.Join(texts, "\n")
		if err := o.take(title + text); err != nil {
			return nil, err
		}
		if title != "" || text != "" {
			parts = append(parts, Part{Page: i + 1, Heading: heading(title), Text: text})
		}
	}
	return parts, nil
}

// ─── OpenDocument ───────────────────────────────────────────────────────────

// written is the text of a paragraph, as the person sees it.
func written(paragraph *element) string {
	var out strings.Builder
	var walk func(*element)
	walk = func(e *element) {
		for _, c := range e.in {
			switch c.name {
			case "":
				// A line that the file broke for itself is one space.
				out.WriteString(strings.NewReplacer("\r", "", "\n", " ").Replace(c.text))
			case "s":
				count, err := strconv.Atoi(c.attrs["c"])
				if err != nil {
					count = 1
				}
				out.WriteString(strings.Repeat(" ", max(0, min(count, 100))))
			case "tab":
				out.WriteByte('\t')
			case "line-break":
				out.WriteByte('\n')
			case "annotation", "tracked-changes", "hidden-text":
			case "page-number":
				// LibreOffice's place for a number that it fills in itself.
				if text := c.all(); text != "<number>" {
					out.WriteString(text)
				}
			default:
				walk(c)
			}
		}
	}
	walk(paragraph)
	return out.String()
}

// openBlocks gives the paragraphs and rows, in order.
func (o *office) openBlocks(e *element, each func(isHeading bool, text string)) error {
	for _, c := range e.in {
		var err error
		switch c.name {
		case "h", "p":
			text := written(c)
			err = o.take(text)
			each(c.name == "h" && strings.TrimSpace(text) != "", text)
		case "table":
			err = o.openRows(c, func(text string) { each(false, text) })
		case "annotation", "tracked-changes", "notes", "forms":
		default:
			if c.name != "section" || c.attrs["display"] != "none" {
				err = o.openBlocks(c, each)
			}
		}
		if err != nil {
			return err
		}
	}
	return nil
}

func (o *office) openRows(table *element, each func(text string)) error {
	for _, r := range table.in {
		switch r.name {
		case "table-row-group", "table-header-rows", "table-rows":
			if err := o.openRows(r, each); err != nil {
				return err
			}
		case "table-row":
			if seen := r.attrs["visibility"]; seen != "" && seen != "visible" {
				continue
			}
			var cells []string
			for _, c := range r.in {
				if c.name != "table-cell" && c.name != "covered-table-cell" {
					continue
				}
				var lines []string
				if err := o.openBlocks(c, func(_ bool, text string) { lines = append(lines, text) }); err != nil {
					return err
				}
				text, count := strings.Join(lines, "\n"), 1
				if n, err := strconv.Atoi(c.attrs["number-columns-repeated"]); err == nil && n > 1 {
					count = n
				}
				for range min(count, maxColumns-len(cells)) {
					cells = append(cells, text)
					if err := o.take(text); err != nil {
						return err
					}
				}
			}
			if o.cells -= len(cells); o.cells < 0 {
				return unreadable(tooLarge)
			}
			if text := row(cells); text != "" {
				each(text)
			}
		}
	}
	return nil
}

func openDocument(file []byte, kind string) (o *office, body *element, hidden []string, err error) {
	if o, err = openOffice(file); err != nil {
		return nil, nil, nil, err
	}
	all, err := o.tree("content.xml")
	if err != nil {
		return nil, nil, nil, err
	}
	if body = all.child("body", kind); body == nil {
		return nil, nil, nil, unreadable(damaged)
	}
	// The styles of sheets and slides that aren't shown.
	for _, style := range all.inside("automatic-styles") {
		for _, p := range style.in {
			if p.attrs["display"] == "false" || p.attrs["visibility"] == "hidden" {
				hidden = append(hidden, style.attrs["name"])
			}
		}
	}
	return o, body, hidden, nil
}

func openTextFile(file []byte) ([]Part, error) {
	o, body, _, err := openDocument(file, "text")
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
	err = o.openBlocks(body, func(isHeading bool, text string) {
		if isHeading {
			add()
			head = text
		} else {
			lines = append(lines, text)
		}
	})
	if err != nil {
		return nil, err
	}
	add()
	return parts, nil
}

func openSheetFile(file []byte) ([]Part, error) {
	o, body, hidden, err := openDocument(file, "spreadsheet")
	if err != nil {
		return nil, err
	}
	var parts []Part
	number := 0
	for _, table := range body.in {
		if table.name != "table" {
			continue
		}
		if number++; slices.Contains(hidden, table.attrs["style-name"]) {
			continue
		}
		var rows []string
		if err := o.openRows(table, func(text string) { rows = append(rows, text) }); err != nil {
			return nil, err
		}
		if len(rows) > 0 {
			parts = append(parts, Part{Page: number, Heading: heading(table.attrs["name"]), Text: strings.Join(rows, "\n")})
		}
	}
	return parts, nil
}

func openSlidesFile(file []byte) ([]Part, error) {
	o, body, hidden, err := openDocument(file, "presentation")
	if err != nil {
		return nil, err
	}
	var parts []Part
	number := 0
	for _, page := range body.in {
		if page.name != "page" {
			continue
		}
		if number++; slices.Contains(hidden, page.attrs["style-name"]) {
			continue
		}
		title, texts := "", []string(nil)
		for _, frame := range page.in {
			var lines []string
			if err := o.openBlocks(frame, func(_ bool, text string) { lines = append(lines, text) }); err != nil {
				return nil, err
			}
			text := strings.Join(lines, "\n")
			switch {
			case frame.attrs["class"] == "title" && title == "":
				title = text
			case strings.TrimSpace(text) != "":
				texts = append(texts, text)
			}
		}
		if title != "" || len(texts) > 0 {
			parts = append(parts, Part{Page: number, Heading: heading(title), Text: strings.Join(texts, "\n")})
		}
	}
	return parts, nil
}
