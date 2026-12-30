// =============================================================================
// FILE: nettrades-node/internal/pdf/pdf.go
// PURPOSE:
//
//	Reads the text of a PDF file that the person added (#647), with PDFium,
//	the reader of the Chrome browser; the Coordinator uses it too.
//
//	PDFium comes with the Go library go-pdfium, compiled to WebAssembly. So
//	it is part of this program on every system and needs no installation, and
//	it has only the memory that it is given: no files, no network, no other
//	program. It also runs in a process of its own (Main), started for one file
//	and ended after it, which is one more limit:
//	  - what it needed (some 500 MB) goes back to the computer at once;
//	  - a file that makes it run for too long, or fail, ends that process and
//	    not the NODE;
//	  - on Linux it has the reduced rights of internal/sandbox as well, with
//	    no file of the person and no port.
//
//	Text that isn't visible is read here, as the Coordinator does: the words
//	that text recognition adds to a scan are invisible too. A scan without
//	them has no text, and the answer says so.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package pdf

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os/exec"
	"regexp"
	"runtime"
	"strings"
	"sync"
	"time"

	pdfium "github.com/klippa-app/go-pdfium"
	pdferrors "github.com/klippa-app/go-pdfium/errors"
	"github.com/klippa-app/go-pdfium/requests"
	"github.com/klippa-app/go-pdfium/webassembly"
	"github.com/tetratelabs/wazero"
	"github.com/tetratelabs/wazero/api"
	"github.com/tetratelabs/wazero/experimental"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/documents"
)

const (
	// Command is the hidden subcommand of nettrades-node that reads one file
	// from its standard input.
	Command = "read-pdf"

	// Within is how long one file may take. 2,000 pages take some 20 seconds.
	Within = 5 * time.Minute

	maxPages  = 10_000
	maxOutput = 40 << 20           // bytes that the process may say: more than any text that is kept
	memory    = 1 << 30 / wasmPage // for PDFium, with the file in it
	wasmPage  = 64 << 10
)

// notStarted is the exit code when its rights couldn't be reduced (main.go).
const notStarted = 70

// beginning keeps the first words of a message.
type beginning struct{ bytes.Buffer }

func (b *beginning) Write(p []byte) (int, error) {
	b.Buffer.Write(p[:min(len(p), max(500-b.Len(), 0))])
	return len(p), nil
}

// line is what the process says: a page, or how it ended.
type line struct {
	Page  int    `json:"page,omitempty"`
	Text  string `json:"text,omitempty"`
	Ended string `json:"ended,omitempty"`
}

const (
	endedWell     = "well"
	endedPassword = "password"
	endedDamaged  = "damaged"
	endedPages    = "pages"
)

func unreadable(why string) error { return fmt.Errorf("%w: %s", documents.ErrUnreadable, why) }

// Reader starts the process, one at a time.
type Reader struct {
	Self    string          // this program
	Prepare func(*exec.Cmd) // reduces its rights; nil: they stay
	Within  time.Duration   // 0: Within

	mu sync.Mutex
}

// Read gives the text, page by page.
func (r *Reader) Read(ctx context.Context, file []byte) ([]documents.Part, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	within := r.Within
	if within == 0 {
		within = Within
	}
	short, stop := context.WithTimeout(ctx, within)
	defer stop()
	cmd := exec.CommandContext(short, r.Self, Command)
	cmd.Env = []string{} // it needs to know nothing about this computer
	cmd.Stdin = bytes.NewReader(file)
	cmd.WaitDelay = 5 * time.Second
	said := &beginning{}
	cmd.Stderr = said
	if r.Prepare != nil {
		r.Prepare(cmd)
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("the reader of PDF files didn't start: %w", err)
	}
	parts, ended := listen(out)
	stopped := short.Err() // before stop: whether the time was up
	stop()                 // what it still says is of no use
	_ = cmd.Wait()
	switch {
	case ctx.Err() != nil:
		return nil, ctx.Err()
	case ended == endedWell:
		return parts, nil
	case ended == endedPassword:
		return nil, unreadable("this PDF needs a password")
	case ended == endedPages:
		return nil, unreadable(fmt.Sprintf("it has more than %d pages; split it", maxPages))
	case cmd.ProcessState.ExitCode() == notStarted:
		return nil, fmt.Errorf("the reader of PDF files didn't start: %s", said)
	case stopped != nil:
		return nil, unreadable(fmt.Sprintf("reading it took longer than %v", within))
	}
	return nil, unreadable("this PDF is damaged, or it needs too much memory")
}

func listen(out io.Reader) (parts []documents.Part, ended string) {
	from := json.NewDecoder(io.LimitReader(out, maxOutput))
	for {
		var l line
		if from.Decode(&l) != nil {
			return nil, "" // it ended without saying how
		}
		if l.Ended != "" {
			return parts, l.Ended
		}
		parts = append(parts, documents.Part{Page: l.Page, Text: l.Text})
	}
}

// Main is the process: it reads the file from in and writes lines to out. The
// result is the exit code.
func Main(in io.Reader, out io.Writer) int {
	file, err := io.ReadAll(io.LimitReader(in, documents.MaxFile))
	if err != nil {
		return 1
	}
	to := bufio.NewWriter(out)
	defer to.Flush()
	say := json.NewEncoder(to)
	if err := read(context.Background(), file, func(page int, text string) error { return say.Encode(line{Page: page, Text: text}) }); err != nil {
		ended := endedDamaged
		switch {
		case errors.Is(err, pdferrors.ErrPassword), errors.Is(err, pdferrors.ErrSecurity):
			ended = endedPassword
		case errors.Is(err, errPages):
			ended = endedPages
		}
		_ = say.Encode(line{Ended: ended})
		return 1
	}
	if say.Encode(line{Ended: endedWell}) != nil {
		return 1
	}
	return 0
}

var errPages = errors.New("too many pages")

func read(ctx context.Context, file []byte, page func(int, string) error) error {
	// On all threads it takes a second to prepare PDFium, on one it takes three.
	pool, err := webassembly.Init(webassembly.Config{
		Context: experimental.WithCompilationWorkers(ctx, max(runtime.NumCPU()/2, 1)),
		MaxIdle: 1, MaxTotal: 1,
		FSConfig: wazero.NewFSConfig(), // no folder: without this line it gets the whole disk
		Stdout:   io.Discard, Stderr: io.Discard,
		RuntimeConfig: wazero.NewRuntimeConfig().WithMemoryLimitPages(memory).
			WithCoreFeatures(api.CoreFeaturesV2 | experimental.CoreFeaturesExceptionHandling),
	})
	if err != nil {
		return err
	}
	defer pool.Close()
	reader, err := pool.GetInstance(time.Minute)
	if err != nil {
		return err
	}
	defer reader.Close()
	document, err := reader.OpenDocument(&requests.OpenDocument{File: &file})
	if err != nil {
		return err
	}
	count, err := reader.FPDF_GetPageCount(&requests.FPDF_GetPageCount{Document: document.Document})
	if err != nil {
		return err
	}
	if count.PageCount > maxPages {
		return errPages
	}
	for i := range count.PageCount {
		text, err := textOf(reader, requests.Page{ByIndex: &requests.PageByIndex{Document: document.Document, Index: i}})
		if err != nil {
			text = "" // one damaged page doesn't take the others with it
		}
		if err := page(i+1, tidy(text)); err != nil {
			return err
		}
	}
	return nil
}

func textOf(reader pdfium.Pdfium, page requests.Page) (string, error) {
	words, err := reader.FPDFText_LoadPage(&requests.FPDFText_LoadPage{Page: page})
	if err != nil {
		return "", err
	}
	defer reader.FPDFText_ClosePage(&requests.FPDFText_ClosePage{TextPage: words.TextPage})
	n, err := reader.FPDFText_CountChars(&requests.FPDFText_CountChars{TextPage: words.TextPage})
	if err != nil || n.Count <= 0 {
		return "", err
	}
	// All at once: letter by letter, those outside the first 65,536 are lost.
	text, err := reader.FPDFText_GetText(&requests.FPDFText_GetText{TextPage: words.TextPage, Count: n.Count})
	if err != nil {
		return "", err
	}
	return text.Text, nil
}

// PDFium marks a hyphen at the end of a line, which was put there only to
// break the word.
var broken = regexp.MustCompile("[\x02\ufffe\u00ad]\\s*")

func tidy(text string) string {
	return strings.ReplaceAll(broken.ReplaceAllString(text, ""), "\r\n", "\n")
}
