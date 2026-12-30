package pdf

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/documents"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/sandbox"
)

// The tests start this test program again, as the NODE starts itself.
func TestMain(m *testing.M) {
	if len(os.Args) > 1 {
		switch os.Args[1] {
		case sandbox.Command:
			fmt.Fprintln(os.Stderr, sandbox.Main(os.Args[2:]))
			os.Exit(70)
		case Command:
			os.Exit(Main(os.Stdin, os.Stdout))
		}
	}
	os.Exit(m.Run())
}

func aReader(t testing.TB) *Reader {
	t.Helper()
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	r := &Reader{Self: self}
	if level := sandbox.Detect(true); level == sandbox.LevelFull || level == sandbox.LevelPartial {
		r.Prepare = func(cmd *exec.Cmd) { sandbox.Wrap(cmd, self, sandbox.AlonePolicy()) }
	} else if runtime.GOOS == "linux" {
		t.Log("this kernel has no Landlock: tested without")
	}
	return r
}

// file makes a PDF file with a page for each text; invisible as in a scan with
// text recognition.
func file(invisible bool, more string, pages ...string) []byte {
	var b bytes.Buffer
	var at []int
	object := func(text string) {
		at = append(at, b.Len())
		fmt.Fprintf(&b, "%d 0 obj\n%s\nendobj\n", len(at), text)
	}
	b.WriteString("%PDF-1.7\n")
	object("<< /Type /Catalog /Pages 2 0 R >>")
	kids := ""
	for i := range pages {
		kids += fmt.Sprintf("%d 0 R ", 4+2*i)
	}
	object(fmt.Sprintf("<< /Type /Pages /Count %d /Kids [%s] >>", len(pages), kids))
	object("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
	for i, text := range pages {
		object(fmt.Sprintf("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F 3 0 R >> >> /Contents %d 0 R >>", 5+2*i))
		mode := 0
		if invisible {
			mode = 3
		}
		stream := fmt.Sprintf("BT /F 12 Tf %d Tr 50 780 Td 16 TL", mode)
		for _, l := range strings.Split(text, "\n") {
			stream += " (" + strings.NewReplacer("ü", "\\374", "(", "\\(", ")", "\\)").Replace(l) + ") Tj T*"
		}
		stream += " ET"
		object(fmt.Sprintf("<< /Length %d >>\nstream\n%s\nendstream", len(stream), stream))
	}
	start := b.Len()
	fmt.Fprintf(&b, "xref\n0 %d\n0000000000 65535 f \n", len(at)+1)
	for _, n := range at {
		fmt.Fprintf(&b, "%010d 00000 n \n", n)
	}
	fmt.Fprintf(&b, "trailer\n<< /Size %d /Root 1 0 R %s >>\nstartxref\n%d\n%%%%EOF\n", len(at)+1, more, start)
	return b.Bytes()
}

func TestThePagesOfAPDF(t *testing.T) {
	parts, err := aReader(t).Read(t.Context(), file(false, "", "Der Mieter kann\nkündigen (drei Monate).", "", "The third page."))
	if err != nil || len(parts) != 3 {
		t.Fatal(parts, err)
	}
	for i, want := range []string{"Der Mieter kann\nkündigen (drei Monate).", "", "The third page."} {
		if parts[i].Page != i+1 || strings.TrimSpace(parts[i].Text) != want {
			t.Errorf("%d: %q", parts[i].Page, parts[i].Text)
		}
	}
	// What text recognition found in a scan.
	parts, err = aReader(t).Read(t.Context(), file(true, "", "A scanned letter."))
	if err != nil || strings.TrimSpace(parts[0].Text) != "A scanned letter." {
		t.Fatal(parts, err)
	}
}

func TestWhatCantBeRead(t *testing.T) {
	good := file(false, "", "Words.")
	for what, f := range map[string][]byte{
		"needs a password":  file(false, "/Encrypt << /Filter /Standard /V 1 /R 2 /P -4 /O <"+strings.Repeat("11", 32)+"> /U <"+strings.Repeat("22", 32)+"> >> /ID [<00> <00>]", "Words."),
		"is damaged":        good[:0],
		"this PDF is dam":   []byte("%PDF-1.7\nnothing that is here"),
		"this PDF is damag": bytes.Repeat([]byte{0xff}, 100_000),
	} {
		if _, err := aReader(t).Read(t.Context(), f); !errors.Is(err, documents.ErrUnreadable) || !strings.Contains(err.Error(), what) {
			t.Errorf("%s: %v", what, err)
		}
	}
}

// A process that doesn't end is ended.
func TestTheTimeIsLimited(t *testing.T) {
	r := aReader(t)
	r.Within = 50 * time.Millisecond // before PDFium is prepared
	began := time.Now()
	if _, err := r.Read(t.Context(), file(false, "", "Words.")); !errors.Is(err, documents.ErrUnreadable) || !strings.Contains(err.Error(), "longer") {
		t.Fatal(err)
	}
	if took := time.Since(began); took > 10*time.Second {
		t.Fatal(took)
	}
	ctx, stop := context.WithCancel(t.Context())
	stop()
	if _, err := aReader(t).Read(ctx, file(false, "", "Words.")); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}

// Without its last line it isn't known whether it is the whole text.
func TestHalfAnAnswerIsNone(t *testing.T) {
	var b bytes.Buffer
	say := json.NewEncoder(&b)
	_ = say.Encode(line{Page: 1, Text: "a"})
	if _, ended := listen(bytes.NewReader(b.Bytes())); ended != "" {
		t.Fatal(ended)
	}
	_ = say.Encode(line{Ended: endedWell})
	if parts, ended := listen(&b); ended != endedWell || len(parts) != 1 {
		t.Fatal(parts, ended)
	}
}

func TestAWordAtTheEndOfALine(t *testing.T) {
	for text, want := range map[string]string{"applica\x02\r\ntions": "applications", "a\ufffeb\u00adc": "abc", "one\r\ntwo": "one\ntwo", "co-op": "co-op"} {
		if got := tidy(text); got != want {
			t.Errorf("%q: %q", text, got)
		}
	}
}

// TestYourOwnFile shows what is read in a file:
//
//	NETTRADES_PDF=/folder/file.pdf go test -run YourOwnFile -v ./internal/pdf
func TestYourOwnFile(t *testing.T) {
	path := os.Getenv("NETTRADES_PDF")
	f := file(false, "", "Words.")
	if path != "" {
		var err error
		if f, err = os.ReadFile(path); err != nil {
			t.Fatal(err)
		}
	}
	began := time.Now()
	parts, err := aReader(t).Read(t.Context(), f)
	if err != nil {
		t.Fatal(err)
	}
	t.Logf("%d pages in %v", len(parts), time.Since(began))
	for _, p := range parts {
		t.Logf("%d: %s", p.Page, p.Text)
	}
}
