// =============================================================================
// FILE: nettrades-node/internal/agent/code.go
// PURPOSE:
//
//	The tool that runs Python which the model writes (#648, ADR-050 decision
//	5): a model is bad at arithmetic and at long tables, and good at writing a
//	few lines that do them right. internal/python is the sandbox.
//
//	The code can change nothing on the computer and reach nothing, so the
//	person isn't asked each time; they turn it on for a chat. It gets copies
//	of files only from the chosen folders, and only when the request has the
//	tools for files too. The caller of a request sees the code. The record on
//	this computer has its digest.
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
	"io/fs"
	"path"
	"strings"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python"
)

// CodeLabel is the server_label of the tool for code.
const CodeLabel = "code"

const maxGiven = 10 // files for one piece of code

var runPython = Tool{
	Name: "run_python",
	Description: "Runs Python " + python.Version + " and gives what it prints. Use it for every calculation, for counting, dates and tables. " +
		"Only the standard library is there: no pandas or numpy, no internet and no other files. Nothing is kept for the next call.",
	Parameters: json.RawMessage(`{"type":"object","properties":{"code":{"type":"string","description":"The whole program. It prints its result"},"files":{"type":"array","items":{"type":"string"},"description":"Files of the person that the code needs, for example reports/2026/june.csv. The code opens each with the same name"}},"required":["code"],"additionalProperties":false}`),
}

// CanRun says why no code can run now; nil: it can.
func (r *Runner) CanRun() error {
	if r.Python == nil {
		return python.ErrMissing
	}
	if err := r.Python.Ready(); err != nil {
		return err
	}
	return r.Allowed()
}

const firstLines = 15 // of a table, when code can work with all of it

// beginning is what read_file gives of a table when the model can run code:
// how it is made, and how to work with all of it. Reading thousands of rows
// takes minutes, and a model that adds them up itself is wrong. A model that
// asks for a later line gets it.
func beginning(arguments, text string) string {
	var a struct {
		Path string `json:"path"`
		From int    `json:"from_line"`
	}
	if json.Unmarshal([]byte(arguments), &a) != nil || a.From > 1 {
		return text
	}
	if end := strings.ToLower(path.Ext(a.Path)); end != ".csv" && end != ".tsv" {
		return text
	}
	lines := strings.SplitAfterN(text, "\n", firstLines+1)
	if len(lines) <= firstLines || lines[firstLines] == "" {
		return text
	}
	return strings.Join(lines[:firstLines], "") + fmt.Sprintf("[This is only the beginning. To work with the whole table, call %s with \"files\": [%q], and open it there with the same name.]",
		runPython.Name, a.Path)
}

func (n *run) code(ctx context.Context, it item) (string, error) {
	if err := n.CanRun(); err != nil {
		return "", errors.Join(err, n.write(ctx, it, "refused: "+err.Error()))
	}
	var a struct {
		Code  string   `json:"code"`
		Files []string `json:"files"`
	}
	if err := decode(json.RawMessage(it.Arguments), &a); err != nil {
		return "", errors.Join(err, n.write(ctx, it, "refused: it isn't possible"))
	}
	if err := n.write(ctx, it, "allowed"); err != nil {
		return "", err
	}
	if strings.TrimSpace(a.Code) == "" {
		return "", errors.New("the code is empty")
	}
	files, err := n.given(ctx, a.Files)
	if err != nil {
		return "", err
	}
	text, err := n.Runner.Python.Run(ctx, a.Code, files)
	if err != nil && n.Files && strings.Contains(text, "FileNotFoundError") {
		text += "\nThe code can open a file of the person only when the call names it in \"files\", and only with the same name."
	}
	switch {
	case err != nil && text != "":
		return "", fmt.Errorf("%w. It printed:\n%s", err, text)
	case err != nil:
		return "", err
	case text == "":
		return "The code ran and printed nothing. Print the result.", nil
	}
	return text, nil
}

// given reads the files for the code, by the rules of read_file.
func (n *run) given(ctx context.Context, names []string) ([]python.Input, error) {
	if len(names) == 0 {
		return nil, nil
	}
	if !n.Files {
		return nil, errors.New("the code can't get files: the person hasn't turned on their folders for this chat")
	}
	if len(names) > maxGiven {
		return nil, fmt.Errorf("the code can get %d files at most", maxGiven)
	}
	folders, err := n.folders(ctx)
	if err != nil {
		return nil, err
	}
	var out []python.Input
	left := int64(python.MaxFiles)
	for _, name := range names {
		content, err := copied(folders, name, left)
		if err != nil {
			return nil, err
		}
		left -= int64(len(content))
		out = append(out, python.Input{Name: strings.Trim(strings.ReplaceAll(name, `\`, "/"), "/"), Content: content})
	}
	return out, nil
}

// copied reads a file of a chosen folder, whatever is in it.
func copied(folders []Folder, name string, limit int64) ([]byte, error) {
	f, inside, err := place(folders, name)
	if err != nil {
		return nil, err
	}
	root, err := f.open()
	if err != nil {
		return nil, err
	}
	defer root.Close()
	if info, err := look(root, inside); err != nil || info.IsDir() {
		return nil, notThere(name)
	}
	b, err := bytesOf(root, inside, limit)
	switch {
	case errors.Is(err, fs.ErrNotExist):
		return nil, notThere(name)
	case errors.Is(err, fs.ErrPermission):
		return nil, fmt.Errorf("%q can't be read by this account", name)
	}
	return b, err
}
