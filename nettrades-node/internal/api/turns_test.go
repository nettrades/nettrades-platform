package api

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/turns"
)

// oneModel is an engine that has one model at a time, as the real one: loading
// another one is recorded.
type oneModel struct {
	fakeEngine
	mu     sync.Mutex
	loaded []string
}

func (f *oneModel) Current() string {
	f.mu.Lock()
	defer f.mu.Unlock()
	if len(f.loaded) == 0 {
		return ""
	}
	return f.loaded[len(f.loaded)-1]
}

func (f *oneModel) Ensure(_ context.Context, m string) (string, error) {
	if f.Current() != m {
		f.mu.Lock()
		f.loaded = append(f.loaded, m)
		f.mu.Unlock()
	}
	return f.upstream, nil
}

// An answer that is being written isn't ended by a program that asks another
// model, and a program that asks too much hears so (#296).
func TestAProgramWaitsForTheAnswerThatIsBeingWritten(t *testing.T) {
	writing, goOn := make(chan struct{}, 99), make(chan struct{})
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.WriteString(w, "begun ")
		w.(http.Flusher).Flush()
		writing <- struct{}{}
		select {
		case <-goOn:
			_, _ = io.WriteString(w, "ended")
		case <-r.Context().Done():
		}
	}))
	defer up.Close()
	db := openDB(t)
	keys, err := appkeys.Open(t.Context(), db, filepath.Join(t.TempDir(), "keys.json"))
	if err != nil {
		t.Fatal(err)
	}
	program, _, err := keys.Create("p", []string{appkeys.ScopeInference}, nil)
	if err != nil {
		t.Fatal(err)
	}
	eng := &oneModel{fakeEngine: fakeEngine{upstream: up.URL}}
	ts := httptest.NewServer(New(Deps{Token: tok, Engine: eng, Downloads: &fakeDL{}, Keys: keys, Policy: allFormats(t, true),
		GPUs: func(context.Context) gpu.Result { return gpu.Result{} }}))
	defer ts.Close()
	ask := func(ctx context.Context, model string, as map[string]string) (int, string, string) {
		req, _ := http.NewRequestWithContext(ctx, "POST", ts.URL+"/v1/chat/completions", strings.NewReader(`{"model":"`+model+`"}`))
		for k, v := range as {
			req.Header.Set(k, v)
		}
		r, err := http.DefaultClient.Do(req)
		if err != nil {
			return 0, err.Error(), ""
		}
		defer r.Body.Close()
		b, _ := io.ReadAll(r.Body)
		return r.StatusCode, string(b), r.Header.Get("Retry-After")
	}

	mine, other := make(chan string, 1), make(chan string, 1)
	go func() { _, b, _ := ask(t.Context(), "a.gguf", authed); mine <- b }()
	<-writing
	go func() { _, b, _ := ask(t.Context(), "t.gguf", bearer(program)); other <- b }()
	time.Sleep(200 * time.Millisecond)
	if got := eng.Current(); got != "a.gguf" {
		t.Fatalf("the model was changed to %s while it was writing", got)
	}
	goOn <- struct{}{}
	if got := <-mine; got != "begun ended" {
		t.Errorf("the person's answer: %q", got)
	}
	<-writing
	goOn <- struct{}{}
	if got := <-other; got != "begun ended" || eng.Current() != "t.gguf" {
		t.Errorf("the program's answer: %q from %s", got, eng.Current())
	}

	// It may ask for more than can be answered, up to a limit.
	ctx, stop := context.WithCancel(t.Context())
	var all sync.WaitGroup
	var full atomic.Int32
	for range turns.Places - 1 + turns.MostWaiting + 5 {
		all.Go(func() {
			if code, text, again := ask(ctx, "t.gguf", bearer(program)); code == http.StatusTooManyRequests && again == "5" && strings.Contains(text, "too many requests") {
				if full.Add(1) == 5 {
					stop() // the others would wait for ever: nobody lets them go on
				}
			}
		})
	}
	all.Wait()
	if full.Load() != 5 {
		t.Errorf("%d were refused", full.Load())
	}
	stop()
}
