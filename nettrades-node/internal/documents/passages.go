// =============================================================================
// FILE: nettrades-node/internal/documents/passages.go
// PURPOSE:
//
//	Cuts the text of a document into passages (#647): the pieces that are
//	found, shown to a model and named as a source. The same way as on the
//	Coordinator (src/core/passages.py).
//
//	A passage never crosses a page or a section, so a source leads to one
//	place. A longer one is cut between lines, else between sentences, else
//	between words. The next begins with the end of the one before, because
//	the answer to a question can lie on the cut. The rows of a table keep its
//	first row, which says what the columns are.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package documents

import (
	"strings"
	"unicode"
	"unicode/utf8"
)

const (
	passageSize = 1200 // characters: about 200 words, or one screen of a phone
	overlap     = 200
)

func length(s string) int { return utf8.RuneCountInString(s) }

// pieces of at most passageSize, each with what separates it from the next.
func pieces(text string) (out []string) {
	for line := range strings.SplitAfterSeq(text, "\n") {
		if length(line) <= passageSize {
			out = append(out, line)
			continue
		}
		letters := []rune(line)
		from := 0
		for at := 1; at <= len(letters); at++ {
			// The end of a sentence, or of the line.
			end := at == len(letters) || strings.ContainsRune("。！？", letters[at-1]) ||
				unicode.IsSpace(letters[at-1]) && !unicode.IsSpace(letters[at]) && at >= 2 && strings.ContainsRune(".!?…", letters[at-2])
			if !end {
				continue
			}
			for at-from > passageSize { // no sentence ends for a long time
				stop := from + passageSize
				for s := stop; s > from+passageSize/2; s-- {
					if letters[s-1] == ' ' {
						stop = s
						break
					}
				}
				out, from = append(out, string(letters[from:stop])), stop
			}
			if at > from {
				out, from = append(out, string(letters[from:at])), at
			}
		}
	}
	return out
}

func texts(text string) (out []string) {
	first := ""
	if lines := strings.SplitN(text, "\n", 3); len(lines) > 1 && strings.Contains(lines[0], between) && strings.Contains(lines[1], between) && length(lines[0]) <= passageSize/3 {
		first = lines[0] + "\n"
	}
	var now []string
	size := 0
	for _, piece := range pieces(text) {
		n := length(piece)
		if len(now) > 0 && size+n > passageSize {
			out = append(out, strings.Join(now, ""))
			var again []string
			kept := 0
			if first != "" {
				again, kept = []string{first}, length(first)
			} else {
				from := len(now)
				for from > 0 && kept+length(now[from-1]) <= overlap {
					from--
					kept += length(now[from])
				}
				again = append(again, now[from:]...)
			}
			if kept+n > passageSize {
				again, kept = nil, 0
			}
			now, size = again, kept
		}
		now, size = append(now, piece), size+n
	}
	return append(out, strings.Join(now, ""))
}

// Cut gives the passages of a document, in its order.
func Cut(parts []Part) (out []Part) {
	for _, p := range parts {
		for _, text := range texts(strings.ReplaceAll(p.Text, "\r\n", "\n")) {
			if text = strings.TrimSpace(text); text != "" || p.Heading != "" {
				out = append(out, Part{Page: p.Page, Heading: p.Heading, Text: text})
			}
		}
	}
	return out
}
