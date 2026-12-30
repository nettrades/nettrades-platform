package documents

import (
	"context"
	"errors"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// topics is a stand-in for the model: a number for each topic of a text.
type topics struct {
	ready bool
	err   error
	asked int
}

func (m *topics) Ready() bool { return m.ready }

func (m *topics) of(text string) []float32 {
	v := []float32{0.01, 0, 0}
	for i, words := range [][]string{{"tenant", "kündigen", "wohnung"}, {"soup", "mittagessen"}} {
		for _, w := range words {
			if strings.Contains(strings.ToLower(text), w) {
				v[i+1] = 1
			}
		}
	}
	return v
}

func (m *topics) Passages(_ context.Context, headings, texts []string) (out [][]float32, err error) {
	m.asked += len(texts)
	for i := range texts {
		out = append(out, m.of(headings[i]+" "+texts[i]))
	}
	return out, m.err
}

func (m *topics) Question(_ context.Context, question string) ([]float32, error) {
	return m.of(question), m.err
}

func learnAll(t testing.TB, s *Store) {
	t.Helper()
	for {
		more, err := s.learn(t.Context())
		if err != nil {
			t.Fatal(err)
		}
		if !more {
			return
		}
	}
}

func waiting(t *testing.T, s *Store) int {
	t.Helper()
	n, err := s.Waiting(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	return n
}

func TestAnotherLanguageIsFoundByMeaning(t *testing.T) {
	s, _, _ := aStore(t)
	m := &topics{ready: true}
	s.Meaning = m
	lease := add(t, s, "lease.md", "The tenant can cancel three months before.")
	add(t, s, "canteen.md", strings.Repeat("There is soup on Monday.\n", 500)) // many passages
	const question = "Wie kann ich die Wohnung kündigen?"
	if found := find(t, s, question); len(found) != 0 {
		t.Fatalf("before it is learned: %+v", found)
	}
	all := waiting(t, s)
	learnAll(t, s)
	if waiting(t, s) != 0 || m.asked != all || all < 10 {
		t.Fatalf("%d wait, %d asked of %d", waiting(t, s), m.asked, all)
	}
	found, meaning, err := s.Search(t.Context(), question, 1)
	if err != nil || !meaning || len(found) != 1 || found[0].Document != lease.ID {
		t.Fatalf("%+v %v %v", found, meaning, err)
	}
	// A new document is learned without the others.
	add(t, s, "more.md", "Der Mieter kann die Wohnung kündigen.")
	learnAll(t, s)
	if m.asked != all+1 || find(t, s, question)[0].Name != "more.md" {
		t.Fatalf("%d asked, %+v", m.asked, find(t, s, question)[0])
	}
	// What was removed is found by neither.
	if err := s.Remove(t.Context(), lease.ID); err != nil {
		t.Fatal(err)
	}
	for _, p := range find(t, s, question) {
		if p.Document == lease.ID {
			t.Fatal("it was found after it was removed")
		}
	}
	if err := s.Forget(t.Context()); err != nil || waiting(t, s) != all {
		t.Fatal(err, waiting(t, s))
	}
}

func TestTheWordsAreThereWhenTheModelIsnt(t *testing.T) {
	s, _, _ := aStore(t)
	m := &topics{ready: true, err: errors.New("no memory")}
	s.Meaning = m
	add(t, s, "lease.md", "The tenant can cancel three months before.")
	if more, err := s.learn(t.Context()); more || err == nil {
		t.Fatal(more, err)
	}
	found, meaning, err := s.Search(t.Context(), "cancel", 5)
	if err != nil || meaning || len(found) != 1 {
		t.Fatalf("%+v %v %v", found, meaning, err)
	}
	m.err, m.ready = nil, false
	if _, meaning, err := s.Search(t.Context(), "cancel", 5); err != nil || meaning {
		t.Fatal(meaning, err)
	}
}

// Learn goes on as soon as a document comes, and ends with its context.
func TestLearningInTheBackground(t *testing.T) {
	s, _, _ := aStore(t)
	s.Meaning = &topics{ready: true}
	ctx, stop := context.WithCancel(t.Context())
	ended := make(chan struct{})
	go func() { s.Learn(ctx, t.Logf); close(ended) }()
	add(t, s, "lease.md", "The tenant can cancel three months before.")
	for until := time.Now().Add(10 * time.Second); waiting(t, s) > 0; {
		if time.Now().After(until) {
			t.Fatal("it isn't learned")
		}
		time.Sleep(5 * time.Millisecond)
	}
	stop()
	<-ended
}

// During a pause nothing is learned, and after it all that waited is.
func TestAPauseInLearning(t *testing.T) {
	s, _, _ := aStore(t)
	s.Meaning = &topics{ready: true}
	var paused atomic.Bool
	paused.Store(true)
	asked := make(chan struct{}, 100)
	s.Paused = func() bool { asked <- struct{}{}; return paused.Load() }
	ctx, stop := context.WithCancel(t.Context())
	ended := make(chan struct{})
	go func() { s.Learn(ctx, t.Logf); close(ended) }()
	<-asked
	add(t, s, "lease.md", "The tenant can cancel three months before.")
	<-asked // it looked again for the new document
	if waiting(t, s) == 0 {
		t.Error("learned during the pause")
	}
	paused.Store(false)
	for until := time.Now().Add(10 * time.Second); waiting(t, s) > 0; time.Sleep(5 * time.Millisecond) {
		s.Wake()
		if time.Now().After(until) {
			t.Fatal("it isn't learned after the pause")
		}
	}
	stop()
	<-ended
}

func TestTwoListsMakeOne(t *testing.T) {
	h := func(names string) (out []hit) {
		for _, n := range names {
			out = append(out, hit{string(n), 1, 1})
		}
		return out
	}
	got := ""
	for _, x := range together(h("abc"), h("cd")) {
		got += x.document
	}
	if got != "cdab" { // c is in both; a place in the second list counts twice
		t.Fatal(got)
	}
	// nearest keeps the best ones, in order.
	s, _, _ := aStore(t)
	s.Meaning = &topics{ready: true}
	add(t, s, "a.md", strings.Repeat("There is soup on Monday.\n", 5000)+"The tenant can cancel.")
	learnAll(t, s)
	found, err := s.nearest(t.Context(), []float32{0, 1, 0})
	if err != nil || len(found) != each || !slices.IsSortedFunc(found, order) || found[0].score <= found[1].score {
		t.Fatalf("%d %v", len(found), err)
	}
}
