// =============================================================================
// FILE: nettrades-node/internal/embedder/embedder.go
// PURPOSE:
//
//	Turns texts into vectors, so that a passage is found by what it means and
//	not only by its words (#647). The same model as on the Coordinator
//	(src/core/embeddings.py): EmbeddingGemma 2, shortened to 512 numbers.
//
//	It is a file of 310 MB that the person gets when they want it. Where it
//	comes from and its SHA-256 are fixed here, because vectors of two models
//	can't be compared. It isn't in the models folder: nobody chats with it.
//
//	The engine is a second llama-server, with the same reduced rights as the
//	first one. It works on the processor, on half of its threads and with a low
//	priority, so the model that answers keeps the graphics card and comes
//	first. It ends ten minutes after the last text.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package embedder

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"runtime"
	"strconv"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
)

const (
	// Size is how many numbers a vector has.
	Size = 512
	// FileBytes is how large the model is.
	FileBytes = 309_855_456

	file   = "embeddinggemma-2-Q8_0.gguf"
	digest = "2188ac1deca4b77dffefd603c2776a9d76d9d74ec01841392982ebb840b09135"

	idle     = 10 * time.Minute
	needs    = 1500 << 20 // bytes of free memory before it starts: it takes about half of that
	maxRunes = 6000
	short    = 200 // characters: never too long for the engine
)

// Sites are where the model can come from, each at a fixed version.
var Sites = map[string]string{
	"huggingface": "https://huggingface.co/ggml-org/embeddinggemma-2-GGUF/resolve/6ea3e3a309d12a4779cfda98b8c19800d2d5da71/" + file,
	"modelscope":  "https://www.modelscope.cn/models/ggml-org/embeddinggemma-2-GGUF/resolve/5ad9578640eeb5229d2b761af891a977c92e88ae/" + file,
}

// The states of the model.
const (
	StateAbsent      = "absent"
	StateDownloading = "downloading"
	StateReady       = "ready"
)

var (
	// ErrUnavailable: there are no vectors now.
	ErrUnavailable = errors.New("the search by meaning isn't available now")
	// ErrSite: the model doesn't come from there.
	ErrSite = errors.New("the model comes from huggingface or modelscope")
)

// Status is the model as the person sees it.
type Status struct {
	State      string `json:"state"`
	Bytes      int64  `json:"bytes"` // of the whole file
	Downloaded int64  `json:"downloaded_bytes,omitempty"`
	Speed      int64  `json:"bytes_per_second,omitempty"`
	Why        string `json:"why,omitempty"` // why the last download ended
}

// Downloads is what is needed from internal/models.
type Downloads interface {
	Start(ctx context.Context, req models.Request) (models.Job, error)
	List() []models.Job
	Remove(ctx context.Context, id string) error
}

// Embedder gives vectors. It is safe for concurrent use.
type Embedder struct {
	eng       *engine.Manager
	downloads Downloads
	available func() uint64 // bytes of free memory; 0: not known
	client    *http.Client

	mu    sync.Mutex
	using int
	timer *time.Timer
}

// New uses the engine of cfg for the one model in cfg.ModelsDir.
func New(cfg engine.Config, downloads Downloads, available func() uint64) *Embedder {
	threads := strconv.Itoa(max(runtime.NumCPU()/2, 1))
	cfg.ExtraArgs = []string{"--embedding", "--device", "none", "--ctx-size", "8192", "--batch-size", "2048", "--ubatch-size", "2048",
		"--parallel", "4", "--threads", threads, "--threads-batch", threads, "--prio", "-1", "--offline"}
	cfg.Admit = func(context.Context, string, string) error {
		if free := available(); free > 0 && free < needs {
			return fmt.Errorf("%w: this computer has too little free memory", ErrUnavailable)
		}
		return nil
	}
	return &Embedder{eng: engine.New(cfg), downloads: downloads, available: available, client: &http.Client{}}
}

// Ready: the model is here.
func (e *Embedder) Ready() bool {
	all, err := e.eng.Models()
	if err != nil {
		return false
	}
	for _, m := range all {
		if m.Name == file {
			return true
		}
	}
	return false
}

// Status says whether the model is here or on its way.
func (e *Embedder) Status() Status {
	s := Status{State: StateAbsent, Bytes: FileBytes}
	if e.Ready() {
		s.State = StateReady
		return s
	}
	for _, j := range e.downloads.List() {
		s.Downloaded, s.Speed, s.Why = j.Downloaded, j.Speed, j.Error
		if j.State == models.StateRunning {
			s.State = StateDownloading
		}
	}
	return s
}

// Get begins to download the model, or goes on with it.
func (e *Embedder) Get(ctx context.Context, site string) error {
	url, ok := Sites[site]
	if !ok {
		return ErrSite
	}
	if s := e.Status(); s.State != StateAbsent {
		return nil
	}
	_, err := e.downloads.Start(ctx, models.Request{URL: url, Filename: file, SHA256: digest})
	return err
}

// Remove deletes the model, also one that is on its way.
func (e *Embedder) Remove(ctx context.Context) error {
	for _, j := range e.downloads.List() {
		if err := e.downloads.Remove(ctx, j.ID); err != nil {
			return err
		}
	}
	if !e.Ready() {
		return nil
	}
	_, err := e.eng.Delete(ctx, file)
	return err
}

// Close ends the engine.
func (e *Embedder) Close(ctx context.Context) error { return e.eng.Close(ctx) }

// begin keeps the engine until the function that it gives is called.
func (e *Embedder) begin() func() {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.using++
	if e.timer != nil {
		e.timer.Stop()
	}
	return func() {
		e.mu.Lock()
		defer e.mu.Unlock()
		if e.using--; e.using == 0 {
			e.timer = time.AfterFunc(idle, e.rest)
		}
	}
}

// rest ends the engine when nobody has used it.
func (e *Embedder) rest() {
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.using > 0 {
		return
	}
	_, _ = e.eng.Unload(context.Background())
}

// Passages gives a vector for each text, with the heading that it is under.
func (e *Embedder) Passages(ctx context.Context, headings, texts []string) ([][]float32, error) {
	all := make([]string, len(texts))
	for i, text := range texts {
		heading := headings[i]
		if heading == "" {
			heading = "none"
		}
		all[i] = "title: " + heading + " | text: " + text // what the model was trained with (its model card)
	}
	return e.vectors(ctx, all)
}

// Question gives the vector that is compared with those of the passages.
func (e *Embedder) Question(ctx context.Context, question string) ([]float32, error) {
	all, err := e.vectors(ctx, []string{"task: search result | query: " + question})
	if err != nil {
		return nil, err
	}
	return all[0], nil
}

var errTooLong = errors.New("a text is too long for the engine")

func (e *Embedder) vectors(ctx context.Context, texts []string) ([][]float32, error) {
	if !e.Ready() {
		return nil, ErrUnavailable
	}
	defer e.begin()()
	base, err := e.eng.Ensure(ctx, file)
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrUnavailable, err)
	}
	for i := range texts {
		texts[i] = first(texts[i], maxRunes)
	}
	return e.ask(ctx, base, texts)
}

func first(text string, runes int) string {
	n := 0
	for i := range text {
		if n == runes {
			return text[:i]
		}
		n++
	}
	return text
}

// ask is once for all texts. In some scripts a passage has more tokens than the
// engine takes at once; then its beginning must do.
func (e *Embedder) ask(ctx context.Context, base string, texts []string) ([][]float32, error) {
	out, err := e.once(ctx, base, texts)
	if !errors.Is(err, errTooLong) {
		return out, err
	}
	if len(texts) == 1 {
		n := len([]rune(texts[0]))
		if n <= short {
			return nil, fmt.Errorf("%w: the engine refuses a short text", ErrUnavailable)
		}
		return e.ask(ctx, base, []string{first(texts[0], n/2)})
	}
	out = nil
	for _, text := range texts {
		one, err := e.ask(ctx, base, []string{text})
		if err != nil {
			return nil, err
		}
		out = append(out, one...)
	}
	return out, nil
}

func (e *Embedder) once(ctx context.Context, base string, texts []string) ([][]float32, error) {
	body, err := json.Marshal(map[string]any{"input": texts})
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, base+"/v1/embeddings", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+e.eng.UpstreamKey())
	r, err := e.client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrUnavailable, err)
	}
	defer r.Body.Close()
	switch r.StatusCode {
	case http.StatusOK:
	case http.StatusBadRequest, http.StatusInternalServerError:
		return nil, errTooLong
	default:
		return nil, fmt.Errorf("%w: the engine answered %d", ErrUnavailable, r.StatusCode)
	}
	var got struct {
		Data []struct {
			Index     int       `json:"index"`
			Embedding []float32 `json:"embedding"`
		} `json:"data"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 64<<20)).Decode(&got); err != nil {
		return nil, fmt.Errorf("%w: %w", ErrUnavailable, err)
	}
	out := make([][]float32, len(texts))
	for _, d := range got.Data {
		if d.Index < 0 || d.Index >= len(out) || len(d.Embedding) < Size {
			continue
		}
		out[d.Index] = unit(d.Embedding[:Size])
	}
	for _, v := range out {
		if v == nil {
			return nil, fmt.Errorf("%w: the engine gave the wrong vectors", ErrUnavailable)
		}
	}
	return out, nil
}

// unit gives a vector the length 1 again: it was shortened. nil: it has none.
func unit(v []float32) []float32 {
	sum := 0.0
	for _, x := range v {
		sum += float64(x) * float64(x)
	}
	if sum == 0 || math.IsNaN(sum) || math.IsInf(sum, 0) {
		return nil
	}
	by := float32(1 / math.Sqrt(sum))
	for i := range v {
		v[i] *= by
	}
	return v
}
