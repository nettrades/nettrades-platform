package documents

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"math/rand/v2"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/embedder"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

const aKey = "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff"

// aStore has the encryption of the NODE, and says where its database is.
func aStore(t testing.TB) (*Store, *store.DB, string) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "node.db")
	db, err := store.Open(t.Context(), path)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	return New(db, vault(db, aKey)), db, path
}

func vault(db *store.DB, key string) *history.Store {
	return history.New(db, func(fits func(string) bool, _ bool) (string, error) {
		if !fits(key) {
			return "", errors.New("another key")
		}
		return key, nil
	}, func() history.Rules { return history.Rules{} })
}

func add(t testing.TB, s *Store, name, text string) Document {
	t.Helper()
	d, err := s.Add(t.Context(), name, []byte(text))
	if err != nil {
		t.Fatal(err)
	}
	return d
}

func find(t testing.TB, s *Store, question string) []Passage {
	t.Helper()
	found, _, err := s.Search(t.Context(), question, 5)
	if err != nil {
		t.Fatal(err)
	}
	return found
}

func TestADocumentIsFoundAndLeadsToItsPassage(t *testing.T) {
	s, _, _ := aStore(t)
	add(t, s, "canteen.md", "# Lunch\nThere is soup on Monday.")
	d := add(t, s, `C:\Users\me\lease.md`, "# Rent\nIt is 900 euro.\n# Notice\nThe tenant can cancel three months before.")
	if d.Name != "lease.md" || d.Passages != 2 {
		t.Fatalf("%+v", d)
	}
	found := find(t, s, "When must a tenant have cancelled?")
	if len(found) == 0 || found[0].Document != d.ID || found[0].Heading != "Notice" || found[0].Number != 2 || found[0].Name != "lease.md" {
		t.Fatalf("%+v", found)
	}
	again, err := s.Passage(t.Context(), found[0].Document, found[0].Number)
	if err != nil || again != found[0] {
		t.Fatalf("%+v %v", again, err)
	}
	if found := find(t, s, "zebra"); len(found) != 0 {
		t.Fatalf("%+v", found)
	}
}

func TestARemovedDocumentIsNeverFoundAgain(t *testing.T) {
	s, _, _ := aStore(t)
	d := add(t, s, "a.txt", "The secret word is marzipan.")
	add(t, s, "b.txt", "Marzipan is made of almonds.")
	if len(find(t, s, "marzipan")) != 2 {
		t.Fatal("both have it")
	}
	// A search that has its places already reads them after the removal.
	places, err := s.rank(t.Context(), "marzipan")
	if err != nil || len(places) != 2 {
		t.Fatal(places, err)
	}
	if err := s.Remove(t.Context(), d.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Passage(t.Context(), d.ID, 1); !errors.Is(err, ErrNotFound) {
		t.Fatal(err)
	}
	if found := find(t, s, "marzipan"); len(found) != 1 || found[0].Name != "b.txt" {
		t.Fatalf("%+v", found)
	}
	if err := s.Remove(t.Context(), d.ID); !errors.Is(err, ErrNotFound) {
		t.Fatal(err)
	}
}

func TestNothingIsReadableInTheDatabase(t *testing.T) {
	s, _, path := aStore(t)
	d := add(t, s, "bonus-plan.txt", "The marzipan project starts in May.")
	find(t, s, "marzipan")
	files, _ := filepath.Glob(path + "*")
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for _, word := range []string{"marzipan", "bonus-plan"} {
			if bytes.Contains(b, []byte(word)) {
				t.Fatalf("%s has %q", filepath.Base(f), word)
			}
		}
	}
	if d.ID == "" {
		t.Fatal("no document")
	}
}

func TestAnotherKeyOrPlace(t *testing.T) {
	s, db, _ := aStore(t)
	a, b := add(t, s, "a.txt", "One about apples."), add(t, s, "b.txt", "One about pears.")
	other := New(db, vault(db, strings.Repeat("ab", 32)))
	if _, _, err := other.Search(t.Context(), "apples", 5); !errors.Is(err, history.ErrLocked) {
		t.Fatal(err)
	}
	// It can be removed also without the key.
	list, err := other.List(t.Context())
	if err != nil || len(list) != 2 || list[0].Name != "" {
		t.Fatalf("%+v %v", list, err)
	}
	if _, err := db.ExecContext(t.Context(), "UPDATE document_passage SET text = (SELECT text FROM document_passage WHERE document = ?) WHERE document = ?", a.ID, b.ID); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.Search(t.Context(), "apples", 5); !errors.Is(err, ErrDamaged) {
		t.Fatal("a passage was read in another one's place:", err)
	}
	if err := other.Remove(t.Context(), b.ID); err != nil {
		t.Fatal(err)
	}
	if found := find(t, s, "apples"); len(found) != 1 {
		t.Fatalf("%+v", found)
	}
}

func TestThereIsRoomForSoMany(t *testing.T) {
	s, db, _ := aStore(t)
	d := add(t, s, "a.txt", "One.")
	if _, err := db.ExecContext(t.Context(), "UPDATE document SET passages = ? WHERE id = ?", MaxPassages, d.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Add(t.Context(), "b.txt", []byte("Two.")); !errors.Is(err, ErrFull) {
		t.Fatal(err)
	}
}

func TestTheWordsLeaveTheMemory(t *testing.T) {
	s, _, _ := aStore(t)
	add(t, s, "a.txt", "One about apples.")
	find(t, s, "apples")
	s.forget()
	if s.words != nil || len(find(t, s, "apples")) != 1 {
		t.Fatal("it isn't read again")
	}
}

func TestFormsOfAWord(t *testing.T) {
	for _, c := range []struct {
		asked, text string
		finds       bool
	}{
		{"kündigen", "Die Kündigung ist schriftlich.", true},
		{"cancelled", "You can cancel it.", true},
		{"CANCEL", "Cancelled orders", true},
		{"car", "A carpet", false},
		{"2026", "2025", false},
		{"interest", "international", false},
		{"通知期限", "租约的通知期限是三个月。", true},
		{"ประกาศ", "วันประกาศผล", true},
		{"договора", "Срок договоров", true},
		{"किराया", "मासिक किराया", true},
	} {
		got := rank(map[string]*words{"d": wordsOf([]Part{{Text: c.text}})}, c.asked)
		if (len(got) > 0) != c.finds {
			t.Errorf("%q in %q: %v", c.asked, c.text, got)
		}
	}
	// The word itself comes before another form of it.
	got := rank(map[string]*words{"d": wordsOf([]Part{{Text: "the rental office"}, {Text: "the rent is due"}})}, "rent")
	best := slices.MaxFunc(got, func(a, b hit) int { return int(1000 * (a.score - b.score)) })
	if len(got) != 2 || best.number != 2 {
		t.Fatal(got)
	}
}

// ─── Reading ────────────────────────────────────────────────────────────────

func docx(t *testing.T, body string, more ...string) []byte {
	t.Helper()
	const ns = `xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"`
	var out bytes.Buffer
	z := zip.NewWriter(&out)
	write := func(name, text string) {
		w, err := z.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		fmt.Fprint(w, strings.ReplaceAll(text, "NS", ns))
	}
	write("word/document.xml", `<?xml version="1.0"?><w:document NS><w:body>`+body+`</w:body></w:document>`)
	for i := 0; i < len(more); i += 2 {
		write(more[i], more[i+1])
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	return out.Bytes()
}

func p(text string) string { return `<w:p><w:r><w:t>` + text + `</w:t></w:r></w:p>` }

func TestAWordDocument(t *testing.T) {
	styles := `<w:styles NS><w:style w:styleId="Top"><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>
		<w:style w:styleId="Mine"><w:basedOn w:val="Top"/></w:style>
		<w:style w:styleId="Ring"><w:basedOn w:val="Ring"/></w:style></w:styles>`
	notes := `<w:footnotes NS><w:footnote>` + p("See page 3.") + `</w:footnote></w:footnotes>`
	body := p("Before.") +
		`<w:p><w:pPr><w:pStyle w:val="Mine"/></w:pPr><w:r><w:t>Notice </w:t></w:r><w:r><w:t>period</w:t></w:r></w:p>` +
		`<w:p><w:r><w:t>Three</w:t><w:tab/><w:t>months</w:t></w:r><w:r><w:rPr><w:vanish/></w:rPr><w:t>HIDDEN</w:t></w:r>` +
		`<w:r><w:rPr><w:vanish w:val="0"/></w:rPr><w:t>.</w:t></w:r><w:del><w:r><w:t>GONE</w:t></w:r></w:del><w:ins><w:r><w:t> New.</w:t></w:r></w:ins>` +
		`<mc:AlternateContent><mc:Choice><w:r><w:t> Box.</w:t></w:r></mc:Choice><mc:Fallback><w:r><w:t>TWICE</w:t></w:r></mc:Fallback></mc:AlternateContent></w:p>` +
		`<w:tbl><w:tr><w:tc>` + p("Name") + `</w:tc><w:tc>` + p("Sum") + `</w:tc></w:tr><w:tr><w:tc>` + p("Rent") + `</w:tc><w:tc>` + p("900") + p("euro") + `</w:tc><w:tc><w:p/></w:tc></w:tr></w:tbl>` +
		`<w:p><w:pPr><w:pStyle w:val="Ring"/></w:pPr><w:r><w:t>End</w:t></w:r></w:p>`
	parts, err := Read("a.DOCX", docx(t, body, "word/styles.xml", styles, "word/footnotes.xml", notes))
	want := []Part{{Text: "Before."}, {Heading: "Notice period", Text: "Three\tmonths. New. Box.\nName | Sum\nRent | 900 euro\nEnd"}, {Heading: "Footnotes", Text: "See page 3."}}
	if err != nil || !slices.Equal(parts, want) {
		t.Fatalf("%+v %v", parts, err)
	}
}

func TestWhatCantBeRead(t *testing.T) {
	deep := strings.Repeat("<w:sdt>", 300) + strings.Repeat("</w:sdt>", 300)
	for name, c := range map[string]struct {
		file []byte
		why  string
	}{
		"a.exe":       {[]byte("x"), "only files that end in"},
		"noending":    {[]byte("x"), "only files that end in"},
		"empty.txt":   {[]byte(" \n "), "no text"},
		"binary.txt":  {[]byte("a\x00b"), "isn't a text"},
		"long.txt":    {bytes.Repeat([]byte("a "), maxText/2+1), "2,000 pages"},
		"large.txt":   {make([]byte, MaxFile+1), "larger than 50 MB"},
		"broken.docx": {[]byte("PK"), "damaged"},
		"empty.docx":  {docx(t, ""), "no text"},
		"xml.docx":    {docx(t, "<w:p>"), "damaged"},
		"deep.docx":   {docx(t, deep), "too large"},
		// 40 MB that take a few kilobytes in the file.
		"bomb.docx": {docx(t, p(strings.Repeat("a", maxXML+1))), "too large"},
		"many.docx": {docx(t, strings.Repeat("<w:p/>", maxNodes+1)), "too large"},
	} {
		if _, err := Read(name, c.file); !errors.Is(err, ErrUnreadable) || !strings.Contains(err.Error(), c.why) {
			t.Errorf("%s: %v", name, err)
		}
	}
}

func TestTheSectionsOfMarkdown(t *testing.T) {
	parts, err := Read("a.md", []byte("Intro\r\n# One #\ntext\n```\n# no heading\n```\n## Two\n### Three\nend"))
	want := []Part{{Text: "Intro"}, {Heading: "One", Text: "text\n```\n# no heading\n```"}, {Heading: "Two"}, {Heading: "Three", Text: "end"}}
	if err != nil || !slices.Equal(parts, want) {
		t.Fatalf("%+v %v", parts, err)
	}
}

// ─── Passages ───────────────────────────────────────────────────────────────

func TestPassages(t *testing.T) {
	var said []string
	for n := range 200 {
		said = append(said, fmt.Sprintf("This is sentence number %d of a long report.", n))
	}
	got := Cut([]Part{{Page: 1, Heading: "Report", Text: strings.Join(said, " ")}, {Page: 2, Text: "Second page."}})
	for _, sentence := range said {
		if !slices.ContainsFunc(got, func(p Part) bool { return strings.Contains(p.Text, sentence) }) {
			t.Fatal("lost: ", sentence)
		}
	}
	if last := got[len(got)-1]; last != (Part{Page: 2, Text: "Second page."}) {
		t.Fatal(last)
	}
	table := "Name | Sum\n" + strings.Repeat("1 | "+strings.Repeat("x", 90)+"\n", 40)
	for _, p := range Cut([]Part{{Text: table}}) {
		if !strings.HasPrefix(p.Text, "Name | Sum\n") {
			t.Fatalf("no first row: %.40q", p.Text)
		}
	}
	texts := []string{table, strings.Join(said, " ")}
	for _, n := range []int{90, 700, 1190, 3000} {
		texts = append(texts, strings.Repeat(strings.Repeat("word ", n/5)+"\n", 30), "a | b\n"+strings.Repeat("1 | "+strings.Repeat("x", n)+"\n", 30))
	}
	var han strings.Builder
	for n := range 5000 {
		han.WriteRune(rune(0x4e00 + n%3000))
	}
	texts = append(texts, han.String())
	for i, text := range texts {
		all := Cut([]Part{{Text: text}})
		if len(all) < 2 {
			t.Errorf("%d: %d passages", i, len(all))
		}
		for _, p := range all {
			if n := length(p.Text); n == 0 || n > passageSize {
				t.Errorf("%d: a passage of %d", i, n)
			}
		}
	}
	if got := Cut([]Part{{Text: " \n "}}); len(got) != 0 {
		t.Fatal(got)
	}
}

// ─── How good and how fast ──────────────────────────────────────────────────

// TestHowGoodItIs asks the questions of XQuAD, as
// scripts/measure-document-search.py does at a Coordinator. It needs the sets:
//
//	NETTRADES_XQUAD=/folder/with/xquad.en.json go test -run HowGood -v ./internal/documents
//
// Without them it asks the few questions that are here. With
// NETTRADES_MEANING=/folder/with/embeddinggemma-2-Q8_0.gguf and
// NETTRADES_LLAMA_SERVER=/path/to/llama-server it searches by meaning too, and
// asks the documents of the first set the questions of every other one: the
// sets have the same ones in several languages.
func TestHowGoodItIs(t *testing.T) {
	sets := map[string]string{"here": `{"data":[{"paragraphs":[
		{"context":"The office is open from nine to five.","qas":[{"question":"When does the office open?"}]},
		{"context":"Bicycles are parked behind the building.","qas":[{"question":"Where can I park my bicycle?"}]},
		{"context":"Expenses are paid within ten days.","qas":[{"question":"How fast is an expense paid?"}]}]}]}`}
	files, _ := filepath.Glob(filepath.Join(os.Getenv("NETTRADES_XQUAD"), "*.json"))
	if os.Getenv("NETTRADES_XQUAD") != "" {
		for _, f := range files {
			b, err := os.ReadFile(f)
			if err != nil {
				t.Fatal(err)
			}
			sets[filepath.Base(f)] = string(b)
		}
	}
	var withMeaning Meaning
	if dir := os.Getenv("NETTRADES_MEANING"); dir != "" {
		e := embedder.New(engine.Config{ServerBin: os.Getenv("NETTRADES_LLAMA_SERVER"), ModelsDir: dir, RunDir: t.TempDir(), Logf: t.Logf}, nil, func() uint64 { return 0 })
		defer e.Close(context.Background())
		withMeaning = e
	}
	var first *Store
	var ids []string // of the first set's documents
	for _, name := range slices.Sorted(maps.Keys(sets)) {
		text := sets[name]
		var set struct {
			Data []struct {
				Paragraphs []struct {
					Context string
					Qas     []struct{ Question string }
				}
			}
		}
		if err := json.Unmarshal([]byte(text), &set); err != nil {
			t.Fatal(err)
		}
		type question struct{ text, document string }
		var asked, theirs []question
		s, _, _ := aStore(t)
		if withMeaning != nil {
			s.Meaning = withMeaning
		}
		n := 0
		var own []string
		for _, d := range set.Data {
			for _, p := range d.Paragraphs {
				if n++; n > 120 {
					break
				}
				id := add(t, s, fmt.Sprint(n, ".txt"), p.Context).ID
				for _, q := range p.Qas {
					asked = append(asked, question{q.Question, id})
					if first != nil && n <= len(ids) {
						theirs = append(theirs, question{q.Question, ids[n-1]})
					}
				}
				own = append(own, id)
			}
		}
		measure := func(what string, s *Store, asked []question) (int, int) {
			all, first, five := 0, 0, 0
			for i := 0; i < len(asked); i += max(len(asked)/200, 1) {
				q := asked[i]
				at := slices.IndexFunc(find(t, s, q.text), func(p Passage) bool { return p.Document == q.document })
				if all++; at == 0 {
					first++
				}
				if at >= 0 {
					five++
				}
			}
			t.Logf("%-22s %d questions: first %.1f %%, first 5 %.1f %%", what, all, 100*float64(first)/float64(all), 100*float64(five)/float64(all))
			return first, all
		}
		if withMeaning != nil {
			began := time.Now()
			learnAll(t, s)
			t.Logf("%s: learned %d documents in %v", name, len(own), time.Since(began))
		}
		if right, all := measure(name, s, asked); 100*right < 80*all {
			t.Errorf("%s: only %d of %d come first", name, right, all)
		}
		if len(theirs) > 0 && withMeaning != nil {
			measure(name+" asked of the first", first, theirs)
		}
		if first == nil && name != "here" {
			first, ids = s, own
		}
	}
}

// BenchmarkSearch has as many passages as a NODE can hold.
func BenchmarkSearch(b *testing.B) {
	s, _, _ := aStore(b)
	var text strings.Builder
	for n := range 5_000_000 {
		fmt.Fprintf(&text, "w%c%c%c%d ", 'a'+n%7, 'a'+n*n%23, 'a'+n%19, n%13)
		if n%400 == 399 {
			text.WriteString("tenants pay the rent.\n")
		}
	}
	began, passages := time.Now(), 0
	for part := range slices.Chunk([]byte(text.String()), 1<<20) {
		d, err := s.Add(context.Background(), "a.txt", part)
		if err != nil {
			b.Fatal(err)
		}
		passages += d.Passages
	}
	b.Logf("added %d passages in %v", passages, time.Since(began))
	began = time.Now()
	find(b, s, "the rent")
	b.Logf("the first question: %v", time.Since(began))
	for b.Loop() {
		find(b, s, "When does the tenant have to pay the rent?")
	}
}

// Reading and finding need no network: this package uses nothing that could.
func TestThereIsNoNetworkInIt(t *testing.T) {
	out, err := exec.Command("go", "list", "-f", `{{join .Imports " "}}`, ".").CombinedOutput()
	if err != nil || !strings.Contains(string(out), "archive/zip") {
		t.Fatalf("%v: %s", err, out)
	}
	for _, name := range strings.Fields(string(out)) {
		if first, _, _ := strings.Cut(name, "/"); first == "net" || first == "syscall" || name == "os/exec" {
			t.Fatal("this package uses ", name)
		}
	}
}

// BenchmarkMeaning compares a question with as many passages as a NODE can hold.
func BenchmarkMeaning(b *testing.B) {
	s, _, _ := aStore(b)
	random := rand.New(rand.NewPCG(1, 2))
	vector := func() []float32 {
		v := make([]float32, 512)
		for i := range v {
			v[i] = random.Float32() - 0.5
		}
		return v
	}
	s.Meaning = given(vector)
	for range 8 {
		add(b, s, "a.md", strings.Repeat("There is soup on Monday, and on Tuesday there is something else.\n", 5000*14))
	}
	began := time.Now()
	learnAll(b, s)
	n := 0
	if err := s.db.QueryRow("SELECT count(*) FROM document_vector").Scan(&n); err != nil {
		b.Fatal(err)
	}
	b.Logf("%d passages, stored in %v", n, time.Since(began))
	began = time.Now()
	if _, err := s.nearest(b.Context(), vector()); err != nil {
		b.Fatal(err)
	}
	b.Logf("the first question: %v", time.Since(began))
	question := vector()
	for b.Loop() {
		if _, err := s.nearest(b.Context(), question); err != nil {
			b.Fatal(err)
		}
	}
}

type given func() []float32

func (given) Ready() bool { return true }
func (g given) Passages(_ context.Context, _, texts []string) (out [][]float32, err error) {
	for range texts {
		out = append(out, g())
	}
	return out, nil
}
func (g given) Question(context.Context, string) ([]float32, error) { return g(), nil }

func TestPDFFiles(t *testing.T) {
	s, _, _ := aStore(t)
	if _, err := s.Add(t.Context(), "a.pdf", []byte("%PDF")); !errors.Is(err, ErrUnreadable) {
		t.Fatal(err)
	}
	s.PDF = func(_ context.Context, file []byte) ([]Part, error) {
		return []Part{{Page: 1, Text: " "}, {Page: 2, Text: string(file)}}, nil
	}
	add(t, s, "Lease.PDF", "The tenant can cancel three months before.")
	if found := find(t, s, "tenant"); len(found) != 1 || found[0].Page != 2 {
		t.Fatalf("%+v", found)
	}
	if _, err := s.Add(t.Context(), "scan.pdf", []byte(" ")); !errors.Is(err, ErrUnreadable) || !strings.Contains(err.Error(), "scan") {
		t.Fatal(err)
	}
}
