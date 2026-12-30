// =============================================================================
// FILE: nettrades-node/internal/documents/words.go
// PURPOSE:
//
//	Finds passages by their words (#647), with BM25, the usual way to rank
//	them: a word counts more when few passages have it, and less each time
//	that a passage repeats it.
//
//	A question seldom has a word in the same form as the text: "cancelled"
//	and "cancel", "kündigen" and "Kündigung". Forms that begin alike count
//	too, a little less. That needs no dictionary and so no list of languages.
//	Chinese, Japanese, Thai and others write no spaces between words: there,
//	each two letters that follow each other count as a word.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package documents

import (
	"math"
	"slices"
	"strings"
	"unicode"
	"unicode/utf8"
)

const (
	k1, b     = 1.2, 0.75
	alike     = 0.6 // what another form of the word counts
	sameStart = 4   // letters that two forms share at least
	otherEnd  = 3   // letters after those, at most
	maxTerms  = 64  // different words of a question
)

type posting struct {
	passage int32 // from 0
	times   int32
}

type word struct {
	text string
	in   []posting
}

// words of one document, sorted.
type words struct {
	all     []word
	lengths []int32 // words in each passage
	total   int
}

type hit struct {
	document string
	number   int
	score    float64
}

var spaceless = []*unicode.RangeTable{unicode.Han, unicode.Hiragana, unicode.Katakana, unicode.Thai, unicode.Lao, unicode.Khmer, unicode.Myanmar}

// split gives each word of a text, in small letters.
func split(text string, each func(string)) {
	var now []rune
	kind := 0 // 1: words with spaces; 2: without
	flush := func() {
		switch {
		case kind == 1:
			each(string(now[:min(len(now), 64)]))
		case len(now) == 1:
			each(string(now))
		default:
			for i := 0; i+1 < len(now); i++ {
				each(string(now[i : i+2]))
			}
		}
		now, kind = now[:0], 0
	}
	for _, r := range text {
		is := 0
		switch {
		case r < utf8.RuneSelf && !unicode.IsLetter(r) && !unicode.IsDigit(r):
		case r >= utf8.RuneSelf && unicode.IsOneOf(spaceless, r):
			is = 2
		case unicode.IsLetter(r), unicode.IsNumber(r), unicode.IsMark(r) && kind != 0:
			is = max(kind, 1)
			if !unicode.IsMark(r) {
				is = 1
			}
		}
		if is != kind {
			flush()
			kind = is
		}
		if is != 0 {
			now = append(now, unicode.ToLower(r))
		}
	}
	flush()
}

func wordsOf(passages []Part) *words {
	w := &words{lengths: make([]int32, len(passages))}
	in := map[string][]posting{}
	for i, p := range passages {
		split(p.Heading+"\n"+p.Text, func(text string) {
			w.lengths[i]++
			at := in[text]
			if n := len(at); n > 0 && at[n-1].passage == int32(i) {
				at[n-1].times++
				return
			}
			in[text] = append(at, posting{int32(i), 1})
		})
		w.total += int(w.lengths[i])
	}
	w.all = make([]word, 0, len(in))
	for text, at := range in {
		w.all = append(w.all, word{strings.Clone(text), slices.Clip(at)})
	}
	slices.SortFunc(w.all, func(a, b word) int { return strings.Compare(a.text, b.text) })
	return w
}

// start is what every other form of a word begins with; empty: it has none.
func start(text string) string {
	letters := []rune(text)
	n := max(sameStart, len(letters)-otherEnd)
	if len(letters) < n || unicode.IsOneOf(spaceless, letters[0]) || slices.ContainsFunc(letters, unicode.IsDigit) {
		return ""
	}
	return string(letters[:n])
}

// form says what a word counts for the word of a question that begins with
// begin.
func form(text, asked, begin string) float64 {
	if text == asked {
		return 1
	}
	same := 0 // bytes
	for i, r := range text {
		if !strings.HasPrefix(asked[min(i, len(asked)):], string(r)) {
			break
		}
		same = i + utf8.RuneLen(r)
	}
	if same < len(begin) || utf8.RuneCountInString(text[same:]) > otherEnd {
		return 0
	}
	return alike
}

func rank(documents map[string]*words, question string) []hit {
	var terms []string
	split(question, func(t string) {
		if len(terms) < maxTerms && !slices.Contains(terms, t) {
			terms = append(terms, t)
		}
	})
	type place struct {
		document string
		passage  int32
	}
	count, total := 0, 0
	for _, d := range documents {
		count, total = count+len(d.lengths), total+d.total
	}
	average := float64(max(total, 1)) / float64(max(count, 1))
	scores := map[place]float64{}
	for _, term := range terms {
		begin := start(term)
		times := map[place]float64{}
		for id, d := range documents {
			from := begin
			if from == "" {
				from = term
			}
			i, _ := slices.BinarySearchFunc(d.all, from, func(w word, t string) int { return strings.Compare(w.text, t) })
			for ; i < len(d.all) && strings.HasPrefix(d.all[i].text, from); i++ {
				counts := 0.0
				if begin != "" {
					counts = form(d.all[i].text, term, begin)
				} else if d.all[i].text == term {
					counts = 1
				}
				if counts == 0 {
					continue
				}
				for _, p := range d.all[i].in {
					times[place{id, p.passage}] += counts * float64(p.times)
				}
			}
		}
		rare := math.Log(1 + (float64(count-len(times))+0.5)/(float64(len(times))+0.5))
		for at, n := range times {
			long := float64(documents[at.document].lengths[at.passage]) / average
			scores[at] += rare * n * (k1 + 1) / (n + k1*(1-b+b*long))
		}
	}
	out := make([]hit, 0, len(scores))
	for at, score := range scores {
		out = append(out, hit{at.document, int(at.passage) + 1, score})
	}
	return out
}
