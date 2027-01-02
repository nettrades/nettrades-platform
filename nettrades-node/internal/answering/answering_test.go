package answering

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
)

// office is a Coordinator with questions, and what it got.
type office struct {
	questions chan string
	next      func(context.Context, string) (*coordlink.Question, error) // nil: from questions
	reads     func(io.Reader) error                                      // nil: everything
	mu        sync.Mutex
	got       []string // the frames of each answer, in short
	offers    atomic.Int64
}

func (o *office) Next(ctx context.Context, sha256 string, busy int) (*coordlink.Question, error) {
	o.offers.Add(1)
	if o.next != nil {
		return o.next(ctx, sha256)
	}
	select {
	case q := <-o.questions:
		return &coordlink.Question{Job: "job", Request: json.RawMessage(q)}, nil
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

func (o *office) Answer(ctx context.Context, job string, r io.Reader) error {
	if o.reads != nil {
		return o.reads(r)
	}
	var said strings.Builder
	defer func() {
		o.mu.Lock()
		defer o.mu.Unlock()
		o.got = append(o.got, said.String())
	}()
	for {
		h := make([]byte, 5)
		if _, err := io.ReadFull(r, h); err != nil {
			if err == io.EOF {
				return nil
			}
			said.WriteString("|cut off")
			return err
		}
		content := make([]byte, binary.BigEndian.Uint32(h[1:]))
		if _, err := io.ReadFull(r, content); err != nil {
			return err
		}
		if h[0] != alive {
			said.WriteString("|" + string(h[0]) + string(content))
		}
	}
}

func (o *office) answers(t *testing.T, n int) []string {
	t.Helper()
	for deadline := time.Now().Add(10 * time.Second); time.Now().Before(deadline); time.Sleep(5 * time.Millisecond) {
		o.mu.Lock()
		got := append([]string{}, o.got...)
		o.mu.Unlock()
		if len(got) >= n {
			return got
		}
	}
	t.Fatalf("fewer than %d answers", n)
	return nil
}

// computer is a worker whose engine is handler, and what the test changes.
type computer struct {
	*Worker
	model                 atomic.Value
	asked, wanted, person atomic.Bool
	running               atomic.Int64
}

func aComputer(t *testing.T, o *office, handler http.HandlerFunc) *computer {
	ts := httptest.NewServer(handler)
	t.Cleanup(ts.Close)
	c := &computer{}
	c.model.Store("m.gguf")
	c.asked.Store(true)
	c.wanted.Store(true)
	c.Worker = &Worker{
		Coordinator: o,
		Asked:       c.asked.Load, Wanted: c.wanted.Load,
		Free: func(ours int) bool { return !c.person.Load() && c.running.Load() <= int64(ours) },
		Model: func(context.Context) (string, string) {
			m := c.model.Load().(string)
			if m == "" {
				return "", ""
			}
			return m, "sha of " + m
		},
		Begin: func(context.Context) (func(), error) {
			c.running.Add(1)
			return func() { c.running.Add(-1) }, nil
		},
		Engine: func(context.Context, string) (string, string, error) { return ts.URL, "engine-key", nil },
		Logf:   t.Logf,
	}
	return c
}

func (c *computer) run(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { c.Run(ctx); close(done) }()
	t.Cleanup(func() {
		cancel()
		select {
		case <-done:
		case <-time.After(5 * time.Second):
			t.Error("it didn't stop")
		}
		if n := c.running.Load(); n != 0 {
			t.Errorf("%d requests were never ended", n)
		}
	})
}

func (c *computer) waitFor(t *testing.T, state string) {
	t.Helper()
	for deadline := time.Now().Add(10 * time.Second); c.Status().State != state; time.Sleep(5 * time.Millisecond) {
		if time.Now().After(deadline) {
			t.Fatalf("%s, not %s", c.Status().State, state)
		}
	}
}

func TestAQuestionGoesToTheEngineAndItsAnswerBack(t *testing.T) {
	o := &office{questions: make(chan string, 3)}
	c := aComputer(t, o, func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		if r.URL.Path != "/v1/chat/completions" || r.Header.Get("Authorization") != "Bearer engine-key" {
			t.Errorf("%s %s", r.URL.Path, r.Header)
		}
		if string(body) == `{"n":2}` {
			w.WriteHeader(400)
			io.WriteString(w, "too long")
			return
		}
		w.Header().Set("Content-Type", "text/event-stream")
		io.WriteString(w, "one\n")
		w.(http.Flusher).Flush()
		time.Sleep(30 * time.Millisecond)
		io.WriteString(w, "two")
	})
	c.run(t)
	o.questions <- `{"n":1}`
	o.questions <- `{"n":2}`
	got := o.answers(t, 2)
	if got[0] != `|H{"status":200,"type":"text/event-stream"}|Done`+"\n|Dtwo|E" {
		t.Error(got[0])
	}
	if !strings.Contains(got[1], `"status":400`) || !strings.HasSuffix(got[1], "|Dtoo long|E") {
		t.Error(got[1])
	}
	c.waitFor(t, Waiting)
	if n := c.Status().Answered; n != 2 {
		t.Error(n)
	}
}

// The file on this computer can have any name.
func TestTheAnswerHasTheNameThatWasAskedFor(t *testing.T) {
	said := `{"model":"m.gguf","choices":[{"message":{"content":"\"model\":\"m.gguf\""}}]}`
	o := &office{questions: make(chan string, 1)}
	c := aComputer(t, o, func(w http.ResponseWriter, _ *http.Request) {
		io.WriteString(w, "data: "+said+"\n\ndata: "+said+"\n\n"+strings.Repeat("x", 2*pieceMax))
	})
	c.run(t)
	o.questions <- `{"model":"Office \"1\""}`
	got := o.answers(t, 1)[0]
	if n := strings.Count(got, `{"model":"Office \"1\"","choices":[{"message":{"content":"\"model\":\"m.gguf\""}}]}`); n != 2 {
		t.Errorf("%d times in %s", n, got[:400])
	}
	if strings.Count(got, "x") != 2*pieceMax+1 { // and one in text/plain
		t.Error("the long line isn't whole")
	}
}

func TestThePersonComesFirst(t *testing.T) {
	o := &office{questions: make(chan string)}
	c := aComputer(t, o, func(http.ResponseWriter, *http.Request) { t.Error("the engine was asked") })
	c.run(t)
	c.waitFor(t, Waiting)
	for _, change := range []struct {
		state     string
		make, end func()
	}{
		{Busy, func() { c.person.Store(true) }, func() { c.person.Store(false) }},
		{Refused, func() { c.wanted.Store(false) }, func() { c.wanted.Store(true) }},
		{Off, func() { c.asked.Store(false) }, func() { c.asked.Store(true) }},
		{NoModel, func() { c.model.Store("") }, func() { c.model.Store("m.gguf") }},
	} {
		change.make()
		c.waitFor(t, change.state)
		select { // the offer was taken back
		case o.questions <- `{}`:
			t.Errorf("%s: a question was taken", change.state)
		case <-time.After(50 * time.Millisecond):
		}
		change.end()
		c.waitFor(t, Waiting)
	}
}

func TestAnotherModelIsOfferedAsWhatItIs(t *testing.T) {
	seen := make(chan string, 10)
	o := &office{}
	o.next = func(ctx context.Context, sha256 string) (*coordlink.Question, error) {
		seen <- sha256
		if sha256 == "sha of theirs.gguf" {
			return nil, coordlink.ErrNotOurs
		}
		<-ctx.Done()
		return nil, ctx.Err()
	}
	c := aComputer(t, o, nil)
	c.run(t)
	c.waitFor(t, Waiting)
	c.model.Store("theirs.gguf")
	c.waitFor(t, NotOurs)
	time.Sleep(50 * time.Millisecond)
	if n := o.offers.Load(); n != 2 {
		t.Errorf("%d offers: it isn't asked again and again", n)
	}
	c.model.Store("m.gguf")
	c.waitFor(t, Waiting)
	for _, want := range []string{"sha of m.gguf", "sha of theirs.gguf", "sha of m.gguf"} {
		if got := <-seen; got != want {
			t.Errorf("%s, not %s", got, want)
		}
	}
}

func TestAModelThatWasStoppedIsntLoadedForOthers(t *testing.T) {
	o := &office{questions: make(chan string, 1)}
	c := aComputer(t, o, func(http.ResponseWriter, *http.Request) { t.Error("the engine was asked") })
	begin := c.Begin
	c.Begin = func(ctx context.Context) (func(), error) {
		c.model.Store("") // in this moment
		return begin(ctx)
	}
	c.run(t)
	o.questions <- `{}`
	if got := o.answers(t, 1); got[0] != `|H{"status":0,"type":""}|E` {
		t.Error(got)
	}
	if n := c.Status().Answered; n != 0 {
		t.Error(n)
	}
}

func TestAnEngineThatBreaksOffIsntAnEnd(t *testing.T) {
	o := &office{questions: make(chan string, 1)}
	c := aComputer(t, o, func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Length", "100")
		io.WriteString(w, "The fig")
		w.(http.Flusher).Flush()
		panic(http.ErrAbortHandler)
	})
	c.run(t)
	o.questions <- `{}`
	if got := o.answers(t, 1); !strings.HasSuffix(got[0], "|DThe fig|cut off") {
		t.Error(got)
	}
}

func TestWhenNobodyWaitsTheEngineStops(t *testing.T) {
	begun, stopped := make(chan struct{}), make(chan struct{})
	o := &office{questions: make(chan string, 1), reads: func(io.Reader) error {
		<-begun
		return coordlink.ErrNobodyWaits
	}}
	c := aComputer(t, o, func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.ReadAll(r.Body)
		close(begun)
		<-r.Context().Done()
		close(stopped)
	})
	c.run(t)
	o.questions <- `{}`
	select {
	case <-stopped:
	case <-time.After(5 * time.Second):
		t.Fatal("the engine goes on")
	}
	c.waitFor(t, Waiting)
}

func TestTheCoordinatorIsntAskedWithoutAPause(t *testing.T) {
	for _, answer := range []error{errors.New("connection refused"), nil} { // nil: 204 at once
		o := &office{next: func(context.Context, string) (*coordlink.Question, error) { return nil, answer }}
		c := aComputer(t, o, nil)
		c.run(t)
		time.Sleep(1200 * time.Millisecond)
		if n := o.offers.Load(); n < 1 || n > 3 {
			t.Errorf("%v: %d offers in a second", answer, n)
		}
		if answer != nil && c.Status().State != Trouble {
			t.Error(c.Status())
		}
	}
}
