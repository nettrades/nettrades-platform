// =============================================================================
// FILE: nettrades-node/internal/agent/documents.go
// PURPOSE:
//
//	The tool that looks in the documents that the person added (#647).
//
//	What it finds has numbers, and the model writes them after what it says.
//	The caller gets the same numbers with the document and the passage, so
//	that the person can look it up. A passage keeps its number in a whole
//	conversation. The caller of a request sees which passages were found, the
//	record on this computer only that there was a search.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package agent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
)

// DocumentsLabel is the server_label of the documents.
const DocumentsLabel = "documents"

const (
	maxPassages = 6       // of one search: about 2,000 tokens
	maxQuestion = 2_000   // characters
	maxNumber   = 100_000 // of a source that a request brings along
)

var searchDocuments = Tool{
	Name:        "search_documents",
	Description: "Searches the documents that the person added, and gives the passages that say most about it, each with its number.",
	Parameters:  json.RawMessage(`{"type":"object","properties":{"query":{"type":"string","description":"What to look for: a question, or words that the passage would have, in the language of the documents"}},"required":["query"],"additionalProperties":false}`),
}

// Source is a passage that the model got.
type Source struct {
	Number   int    `json:"number"`
	Document string `json:"document"`
	Name     string `json:"name"`
	Passage  int    `json:"passage"`
	Page     int    `json:"page,omitempty"`
	Heading  string `json:"heading,omitempty"`
}

func (s Source) key() string { return fmt.Sprint(s.Document, "/", s.Passage) }

// CanSearch says why the documents can't be used now; nil: they can.
func (r *Runner) CanSearch() error {
	if r.Documents == nil {
		return errors.New("the documents can't be read: the NODE's database isn't available")
	}
	return r.Allowed()
}

func (n *run) search(ctx context.Context, it item) (string, error) {
	if err := n.CanSearch(); err != nil {
		return "", errors.Join(err, n.write(ctx, it, "refused: "+err.Error()))
	}
	if err := n.write(ctx, it, "allowed"); err != nil {
		return "", err
	}
	var a struct {
		Query string `json:"query"`
	}
	if err := decode(json.RawMessage(it.Arguments), &a); err != nil {
		return "", err
	}
	if a.Query = strings.TrimSpace(a.Query); a.Query == "" {
		return "", errors.New("the query is empty")
	}
	found, _, err := n.Runner.Documents.Search(ctx, cut(a.Query, maxQuestion), maxPassages)
	if err != nil {
		return "", err
	}
	if len(found) == 0 {
		return "Nothing was found. Other words may find something.", nil
	}
	if n.numbers == nil {
		n.numbers = map[string]int{}
	}
	if n.cited == nil {
		n.cited = map[string][]Source{}
	}
	last := 0
	for _, number := range n.numbers {
		last = max(last, number)
	}
	var out strings.Builder
	for _, p := range found {
		s := Source{Document: p.Document, Name: p.Name, Passage: p.Number, Page: p.Page, Heading: p.Heading}
		if n.numbers[s.key()] == 0 {
			last++
			n.numbers[s.key()] = last
		}
		s.Number = n.numbers[s.key()]
		n.cited[it.CallID] = append(n.cited[it.CallID], s)
		fmt.Fprintf(&out, "[%d] %s", s.Number, p.Name)
		if p.Page > 0 {
			fmt.Fprintf(&out, ", page %d", p.Page)
		}
		if p.Heading != "" {
			out.WriteString(", " + p.Heading)
		}
		out.WriteString("\n" + p.Text + "\n\n")
	}
	return strings.TrimSpace(out.String()), nil
}
