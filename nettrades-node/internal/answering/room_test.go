package answering

import (
	"context"
	"encoding/json"
	"fmt"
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

// several makes c a computer that may answer as many as its engine has places.
func (c *computer) several(o *office, size Size) (somebody *atomic.Bool) {
	somebody = &atomic.Bool{}
	c.More = func() (Coordinator, error) { return o, nil }
	c.Alone = func(context.Context) bool { return !somebody.Load() }
	c.Size = func(context.Context, string) Size { return size }
	return somebody
}

// slow is an engine that writes until the test says stop, and counts.
type slow struct {
	now, most, all atomic.Int64
	stop           chan struct{}
}

func (s *slow) handle(w http.ResponseWriter, r *http.Request) {
	_, _ = io.Copy(io.Discard, r.Body)
	n := s.now.Add(1)
	defer s.now.Add(-1)
	s.all.Add(1)
	for m := s.most.Load(); n > m && !s.most.CompareAndSwap(m, n); m = s.most.Load() {
	}
	select {
	case <-s.stop:
	case <-r.Context().Done():
	}
	_, _ = io.WriteString(w, `{"ok":true}`)
}

func (s *slow) writes(t *testing.T, n int64) {
	t.Helper()
	for late := time.Now().Add(10 * time.Second); s.now.Load() != n; time.Sleep(5 * time.Millisecond) {
		if time.Now().After(late) {
			t.Fatalf("%d answers are being written, want %d", s.now.Load(), n)
		}
	}
}

// stays fails when more than n begin in the next second and a half: a lane looks
// again every half second.
func (s *slow) stays(t *testing.T, n int64) {
	t.Helper()
	s.writes(t, n)
	time.Sleep(3 * look)
	if got := s.now.Load(); got != n {
		t.Fatalf("%d answers are being written, want %d still", got, n)
	}
}

const short = `{"model":"Office","max_tokens":100,"messages":[{"role":"user","content":"hello"}]}`

// A computer that nobody uses, whose model several people ask.
func TestSeveralPeopleAtOnceWhenNobodyIsThere(t *testing.T) {
	o, e := &office{questions: make(chan string, 10)}, &slow{stop: make(chan struct{})}
	c := aComputer(t, o, e.handle)
	c.several(o, Size{Places: 8, Context: 32768})
	for range 6 {
		o.questions <- short
	}
	c.run(t)
	e.stays(t, Most) // never more, whatever the engine has
	if s := c.Status(); s.State != Answering || s.Now != Most {
		t.Errorf("%+v", s)
	}
	close(e.stop)
	o.answers(t, 6)
	if got := e.most.Load(); got != Most {
		t.Errorf("%d at once", got)
	}
}

// Somebody signs in while three answers are being written: those go on, and from
// then on it is one at a time.
func TestOneAtATimeAsSoonAsSomebodyIsThere(t *testing.T) {
	o, e := &office{questions: make(chan string, 10)}, &slow{stop: make(chan struct{})}
	c := aComputer(t, o, e.handle)
	somebody := c.several(o, Size{Places: 3, Context: 32768})
	for range 3 {
		o.questions <- short
	}
	c.run(t)
	e.writes(t, 3)
	somebody.Store(true)
	o.questions <- short
	o.questions <- short
	e.stays(t, 3)
	for n := int64(2); n >= 1; n-- {
		e.stop <- struct{}{}
		e.stays(t, n)
	}
	e.stop <- struct{}{}
	e.stays(t, 1)
	close(e.stop)
	o.answers(t, 5)
}

// The person at the computer uses the model: nobody else's question begins.
func TestNothingBeginsBesideThePerson(t *testing.T) {
	o, e := &office{questions: make(chan string, 10)}, &slow{stop: make(chan struct{})}
	c := aComputer(t, o, e.handle)
	c.several(o, Size{Places: 4, Context: 32768})
	o.questions <- short
	c.run(t)
	e.writes(t, 1)
	c.running.Add(1) // the person's own request
	// The next one comes in the same moment: it is given back, for another
	// computer, or it isn't taken at all.
	o.questions <- short
	e.stays(t, 1)
	c.running.Add(-1)
	o.questions <- short
	e.writes(t, 2)
	close(e.stop)
	o.answers(t, 2)
}

// Long conversations at the same time would fill the context, and the engine then
// ends all of them. So they come one after the other, and nobody loses an answer.
// The engine here does what llama-server does.
func TestLongConversationsDontEndEachOther(t *testing.T) {
	const context = 8192
	var mu sync.Mutex
	used, full := 0, 0
	o := &office{questions: make(chan string, 10)}
	c := aComputer(t, o, func(w http.ResponseWriter, r *http.Request) {
		q, _ := io.ReadAll(r.Body)
		n := needed(q, context).needs()
		mu.Lock()
		used += n
		if used > context {
			full++
		}
		mu.Unlock()
		time.Sleep(50 * time.Millisecond)
		mu.Lock()
		used -= n
		mu.Unlock()
		_, _ = io.WriteString(w, `{"ok":true}`)
	})
	c.several(o, Size{Places: 4, Context: context})
	long := fmt.Sprintf(`{"model":"Office","max_tokens":1500,"messages":[{"role":"user","content":%q}]}`, strings.Repeat("word ", 2000))
	for range 3 {
		o.questions <- long
		o.questions <- short
	}
	c.run(t)
	for _, got := range o.answers(t, 6) {
		if !strings.Contains(got, `"status":200`) {
			t.Errorf("an answer was lost: %s", got)
		}
	}
	mu.Lock()
	defer mu.Unlock()
	if full > 0 {
		t.Errorf("the context was too small %d times", full)
	}
}

func TestWhatAQuestionNeeds(t *testing.T) {
	picture := `{"type":"image_url","image_url":{"url":"data:image/png;base64,` + strings.Repeat("A", 900000) + `"}}`
	for name, c := range map[string]struct {
		question string
		min, max int
	}{
		"short, with a limit":      {short, 100, 120},
		"without a limit":          {`{"messages":[{"role":"user","content":"hello"}]}`, 8192, 8220},
		"the newer name":           {`{"max_completion_tokens":50,"messages":[]}`, 50, 60},
		"a picture isn't its data": {`{"max_tokens":10,"messages":[{"role":"user","content":[` + picture + `]}]}`, 1500, 1600},
		"can't be read":            {`no`, 8192, 8192},
	} {
		if got := needed([]byte(c.question), 32768).needs(); got < c.min || got > c.max {
			t.Errorf("%s: %d tokens, want %d to %d", name, got, c.min, c.max)
		}
	}
	var r room
	long := &one{question: 9000, answer: 100}
	if !r.take(long, 8192) {
		t.Error("one alone always begins: the engine says when it is too long")
	}
	r.leave(long)
	grows := &one{question: 100, answer: 100}
	r.take(grows, 8192)
	grows.written.Store(8000)
	if r.take(&one{question: 100, answer: 100}, 8192) {
		t.Error("an answer that became long isn't counted as it is")
	}
}

func TestTheSizeOfTheEngine(t *testing.T) {
	said, code := `{"total_slots":4,"default_generation_settings":{"n_ctx":8192}}`, 200
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/props" || r.Header.Get("Authorization") != "Bearer k" {
			t.Errorf("%s %s", r.URL.Path, r.Header)
		}
		w.WriteHeader(code)
		_, _ = io.WriteString(w, said)
	}))
	defer ts.Close()
	if got := EngineSize(context.Background(), ts.URL, "k"); got != (Size{4, 8192}) {
		t.Errorf("%+v", got)
	}
	for _, bad := range []string{`{}`, `no`, `{"total_slots":4}`} {
		said = bad
		if got := EngineSize(context.Background(), ts.URL, "k"); got.Places != 1 {
			t.Errorf("%s: %+v", bad, got)
		}
	}
	said, code = `{"total_slots":4,"default_generation_settings":{"n_ctx":8192}}`, 503
	if got := EngineSize(context.Background(), ts.URL, "k"); got.Places != 1 {
		t.Errorf("an engine that isn't ready: %+v", got)
	}
}

// One request at a time is open, and it says how many answers are being written.
func TestTheCoordinatorHearsHowBusyItIs(t *testing.T) {
	e := &slow{stop: make(chan struct{})}
	said := make(chan int, 20)
	var open, most atomic.Int64
	o := &office{}
	c := aComputer(t, o, e.handle)
	c.several(o, Size{Places: 3, Context: 32768})
	asks := counting{o, func(ctx context.Context, busy int) (*coordlink.Question, error) {
		if n := open.Add(1); n > most.Load() {
			most.Store(n)
		}
		defer open.Add(-1)
		said <- busy
		return &coordlink.Question{Job: "j", Request: json.RawMessage(short)}, nil
	}}
	c.Coordinator, c.More = asks, func() (Coordinator, error) { return asks, nil }
	c.run(t)
	e.writes(t, 3)
	for want := range 3 {
		if got := <-said; got != want {
			t.Errorf("busy %d, want %d", got, want)
		}
	}
	if most.Load() != 1 {
		t.Errorf("%d requests were open at once", most.Load())
	}
}

type counting struct {
	*office
	ask func(context.Context, int) (*coordlink.Question, error)
}

func (c counting) Next(ctx context.Context, _ string, busy int) (*coordlink.Question, error) {
	return c.ask(ctx, busy)
}
