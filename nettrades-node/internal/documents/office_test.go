package documents

import (
	"archive/zip"
	"bytes"
	"errors"
	"fmt"
	"slices"
	"strings"
	"testing"
)

// The same documents, and the same answers, as in the Coordinator's
// src/core/tests/test_document_reader.py.

const (
	sheetNS = `xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"`
	relNS   = `xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"`
	slideNS = `xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"`
	odfNS   = `xmlns:office="o" xmlns:text="t" xmlns:table="b" xmlns:style="s" xmlns:draw="d" xmlns:presentation="p"`
)

// archive has the parts: name, text, name, text.
func archive(t testing.TB, parts ...string) []byte {
	t.Helper()
	var out bytes.Buffer
	z := zip.NewWriter(&out)
	for i := 0; i < len(parts); i += 2 {
		w, err := z.Create(parts[i])
		if err != nil {
			t.Fatal(err)
		}
		fmt.Fprint(w, parts[i+1])
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	return out.Bytes()
}

func links(targets ...string) string {
	out := "<Relationships>"
	for i := 0; i < len(targets); i += 2 {
		out += fmt.Sprintf(`<Relationship Id="%s" Target="%s"/>`, targets[i], targets[i+1])
	}
	return out + "</Relationships>"
}

func workbook(t testing.TB, sheets, rows string, more ...string) []byte {
	return archive(t, append([]string{
		"xl/workbook.xml", `<workbook ` + sheetNS + ` ` + relNS + `>` + sheets + `</workbook>`,
		"xl/_rels/workbook.xml.rels", links("a", "worksheets/one.xml", "b", "/xl/worksheets/one.xml"),
		"xl/worksheets/one.xml", `<worksheet ` + sheetNS + `><sheetData>` + rows + `</sheetData></worksheet>`,
	}, more...)...)
}

func odf(t testing.TB, kind, body, styles string) []byte {
	return archive(t, "content.xml", `<office:document-content `+odfNS+`><office:automatic-styles>`+styles+
		`</office:automatic-styles><office:body><office:`+kind+`>`+body+`</office:`+kind+`></office:body></office:document-content>`)
}

func gives(t *testing.T, name string, file []byte, want ...Part) {
	t.Helper()
	parts, err := Read(name, file)
	if err != nil || !slices.Equal(parts, want) {
		t.Fatalf("%s:\n got %+v\nwant %+v\n%v", name, parts, want, err)
	}
}

func TestASpreadsheet(t *testing.T) {
	texts := `<sst ` + sheetNS + `><si><t>Item</t></si><si><r><t>Rent</t></r><r><t> May</t></r><rPh><t>x</t></rPh></si></sst>`
	styles := `<styleSheet ` + sheetNS + `><numFmts><numFmt numFmtId="170" formatCode="dd/mm/yyyy"/><numFmt numFmtId="171" formatCode="0.0 &quot;days&quot;"/></numFmts>` +
		`<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="170"/><xf numFmtId="171"/></cellXfs></styleSheet>`
	rows := `<row><c r="A1" t="s"><v>0</v></c><c r="C1" t="b"><v>1</v></c></row>` +
		`<row><c r="A2" t="s"><v>1</v></c><c r="B2"><f>1+1</f><v>2</v></c><c r="C2" s="1"><v>46150</v></c><c r="D2" s="2"><v>46150.5</v></c><c r="E2" s="3"><v>4.5</v></c></row>` +
		`<row hidden="1"><c r="A3" t="inlineStr"><is><t>not shown</t></is></c></row>` +
		`<row><c r="ZZZ4"><v>9</v></c><c r="B4" t="inlineStr"><is><t>x</t></is></c></row>`
	sheets := `<sheets><sheet name="Costs" sheetId="1" r:id="a"/><sheet name="Secret" state="hidden" r:id="b"/><sheet name="Again" r:id="b"/></sheets>`
	text := "Item |  | TRUE\nRent May | 2 | 2026-05-08 | 2026-05-08 12:00:00 | 4.5\n | x"
	gives(t, "costs.xlsx", workbook(t, sheets, rows, "xl/sharedStrings.xml", texts, "xl/styles.xml", styles),
		Part{Page: 1, Heading: "Costs", Text: text}, Part{Page: 3, Heading: "Again", Text: text})

	// Old programs for the Mac count from another day.
	mac := `<workbookPr date1904="1"/><sheets><sheet name="Mac" r:id="a"/></sheets>`
	gives(t, "mac.xlsx", workbook(t, mac, `<row><c s="1"><v>1</v></c></row>`, "xl/styles.xml", styles),
		Part{Page: 1, Heading: "Mac", Text: "1904-01-02"})
}

func TestAPresentation(t *testing.T) {
	shape := func(text, kind, looks string) string {
		if kind != "" {
			kind = `<p:ph type="` + kind + `"/>`
		}
		lines := ""
		for line := range strings.SplitSeq(text, "|") {
			lines += `<a:p><a:r><a:t>` + line + `</a:t></a:r></a:p>`
		}
		return `<p:sp><p:nvSpPr><p:cNvPr ` + looks + `/><p:nvPr>` + kind + `</p:nvPr></p:nvSpPr><p:txBody>` + lines + `</p:txBody></p:sp>`
	}
	slide := func(shapes, name, more string) string {
		return `<p:` + name + ` ` + slideNS + ` ` + more + `><p:cSld><p:spTree>` + shapes + `</p:spTree></p:cSld></p:` + name + `>`
	}
	table := `<p:graphicFrame><a:graphic><a:graphicData><a:tbl><a:tblPr/><a:tblGrid><a:gridCol/></a:tblGrid><a:tr><a:tc><a:txBody><a:p><a:r><a:t>Rent</a:t></a:r></a:p></a:txBody></a:tc>` +
		`<a:tc><a:txBody><a:p><a:r><a:t>900</a:t></a:r></a:p></a:txBody></a:tc></a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>`
	gives(t, "plan.pptx", archive(t,
		"ppt/presentation.xml", `<p:presentation `+slideNS+` `+relNS+`><p:sldIdLst><p:sldId id="256" r:id="s2"/><p:sldId id="257" r:id="s1"/><p:sldId id="258" r:id="s3"/></p:sldIdLst></p:presentation>`,
		"ppt/_rels/presentation.xml.rels", links("s1", "slides/a.xml", "s2", "slides/b.xml", "s3", "slides/c.xml"),
		"ppt/slides/a.xml", slide(shape("Second", "title", "")+`<p:grpSp>`+shape("One|Two", "", "")+`</p:grpSp>`+table+shape("not shown", "", `hidden="1"`)+shape("7", "sldNum", ""), "sld", ""),
		"ppt/slides/b.xml", slide(shape("First", "ctrTitle", ""), "sld", ""),
		"ppt/slides/c.xml", slide(shape("Old plan", "title", ""), "sld", `show="0"`),
		"ppt/slides/_rels/a.xml.rels", links("n", "../notesSlides/n.xml"),
		"ppt/notesSlides/n.xml", slide(shape("Say hello.", "body", "")+shape("1", "sldNum", ""), "notes", "")),
		Part{Page: 1, Heading: "First"}, Part{Page: 2, Heading: "Second", Text: "One\nTwo\nRent | 900\nSay hello."})
}

func TestOpenDocumentFiles(t *testing.T) {
	body := `<text:tracked-changes><text:p>was here</text:p></text:tracked-changes>` +
		`<text:h>Notice</text:h><text:p>Three<text:s text:c='2'/><text:span>months</text:span><office:annotation><text:p>a remark</text:p></office:annotation>.</text:p>` +
		`<text:section text:display='none'><text:p>not shown</text:p></text:section>` +
		`<text:list><text:list-item><text:p>One</text:p></text:list-item></text:list>`
	gives(t, "a.odt", odf(t, "text", body, ""), Part{Heading: "Notice", Text: "Three  months.\nOne"})

	hidden := `<style:style style:name="h"><style:x %s/></style:style>`
	rows := `<table:table-row><table:table-cell table:number-columns-repeated="2"><text:p>x</text:p></table:table-cell><table:table-cell table:number-columns-repeated="16000"/></table:table-row>`
	gives(t, "a.ods", odf(t, "spreadsheet", `<table:table table:name="A">`+rows+`</table:table><table:table table:name="B" table:style-name="h">`+rows+`</table:table><table:table table:name="C">`+rows+`</table:table>`,
		fmt.Sprintf(hidden, `table:display="false"`)), Part{Page: 1, Heading: "A", Text: "x | x"}, Part{Page: 3, Heading: "C", Text: "x | x"})

	frame := func(class, text string) string {
		return `<draw:frame presentation:class="` + class + `"><draw:text-box><text:p>` + text + `</text:p></draw:text-box></draw:frame>`
	}
	gives(t, "a.odp", odf(t, "presentation", `<draw:page draw:style-name="h">`+frame("title", "Old")+`</draw:page><draw:page>`+frame("title", "New")+frame("outline", "Text")+`<presentation:notes><text:p>Say hello.</text:p><text:p><text:page-number>&lt;number&gt;</text:page-number></text:p></presentation:notes></draw:page>`,
		fmt.Sprintf(hidden, `presentation:visibility="hidden"`)), Part{Page: 2, Heading: "New", Text: "Text\nSay hello.\n"})
}

func TestOfficeFilesThatCantBeRead(t *testing.T) {
	one := `<sheets><sheet name="S" r:id="a"/></sheets>`
	long := strings.Repeat("a", 1<<20)
	cell := `<table:table-cell table:number-columns-repeated="500"><text:p>` + long + `</text:p></table:table-cell>`
	slides := strings.Repeat(`<p:sldId r:id="s"/>`, maxSlides+1)
	for name, c := range map[string]struct {
		file []byte
		why  string
	}{
		"a.xlsx":     {[]byte("PK"), "damaged"},
		"b.xlsx":     {archive(t, "x", "y"), "damaged"},
		"empty.xlsx": {workbook(t, one, ""), "no text"},
		"xml.xlsx":   {workbook(t, one, "<row>"), "damaged"},
		// A small file that names one long text many times.
		"again.xlsx":  {workbook(t, one, `<row>`+strings.Repeat(`<c t="s"><v>0</v></c>`, 100)+`</row>`, "xl/sharedStrings.xml", `<sst `+sheetNS+`><si><t>`+long+`</t></si></sst>`), "2,000 pages"},
		"cells.xlsx":  {workbook(t, one, strings.Repeat(`<row><c r="SF1"><v>1</v></c></row>`, maxCells/maxColumns+1)), "too large"},
		"row.xlsx":    {workbook(t, one, `<row>`+strings.Repeat(`<c/>`, maxRow+1)+`</row>`), "too large"},
		"nested.xlsx": {workbook(t, one, `<row>`+strings.Repeat(`<c>`+strings.Repeat(`<v/>`, 1000)+`</c>`, 300)+`</row>`), "too large"},
		"long.xlsx":   {workbook(t, one, `<row><c x="`+strings.Repeat(long, maxToken>>20+1)+`"/></row>`), "too large"},
		"a.pptx":      {archive(t, "x", "y"), "damaged"},
		"many.pptx":   {archive(t, "ppt/presentation.xml", `<p:presentation `+slideNS+` `+relNS+`><p:sldIdLst>`+slides+`</p:sldIdLst></p:presentation>`), "too large"},
		"a.odt":       {odf(t, "spreadsheet", "", ""), "damaged"},
		"again.ods":   {odf(t, "spreadsheet", `<table:table><table:table-row>`+cell+`</table:table-row></table:table>`, ""), "2,000 pages"},
		"deep.odt":    {odf(t, "text", strings.Repeat("<text:list>", 300)+strings.Repeat("</text:list>", 300), ""), "too large"},
		"entity.odt":  {archive(t, "content.xml", `<!DOCTYPE d [<!ENTITY a SYSTEM "file:///etc/passwd">]><office:document-content `+odfNS+`><office:body><office:text><text:p>&a;</text:p></office:text></office:body></office:document-content>`), "damaged"},
	} {
		if _, err := Read(name, c.file); !errors.Is(err, ErrUnreadable) || !strings.Contains(err.Error(), c.why) {
			t.Errorf("%s: %v", name, err)
		}
	}
}

// What anybody sends ends with an answer: go test -fuzz FuzzOffice.
func FuzzOffice(f *testing.F) {
	for name := range offices {
		f.Add(name, `<a><b id="1">x</b></a>`)
	}
	f.Fuzz(func(t *testing.T, name, text string) {
		if offices[name] == nil {
			return
		}
		_, err := Read("a"+name, archive(t, "content.xml", text, "xl/workbook.xml", text, "xl/_rels/workbook.xml.rels", text,
			"xl/worksheets/one.xml", text, "ppt/presentation.xml", text, "word/document.xml", text))
		if err != nil && !errors.Is(err, ErrUnreadable) {
			t.Fatal(err)
		}
	})
}

func BenchmarkSpreadsheet(b *testing.B) {
	var rows strings.Builder
	for i := range 50_000 {
		fmt.Fprintf(&rows, `<row><c r="A%d"><v>%d</v></c><c r="B%d" t="inlineStr"><is><t>Rent of a flat</t></is></c><c r="C%d"><v>900</v></c></row>`, i, i, i, i)
	}
	file := workbook(b, `<sheets><sheet name="S" r:id="a"/></sheets>`, rows.String())
	b.ReportAllocs()
	for b.Loop() {
		if _, err := Read("a.xlsx", file); err != nil {
			b.Fatal(err)
		}
	}
}
