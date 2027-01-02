package turns

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"testing/synctest"
	"time"
)

// trial keeps the order in which requests had their turns. Time is that of
// synctest: nothing waits for real, and "now" is exact.
type trial struct {
	t     *testing.T
	desk  Desk
	mu    sync.Mutex
	order []string
	done  map[string]func()
}

// ask sends a request and lets it wait. name is how it is called in the order.
func (x *trial) ask(name, who, model string) context.CancelFunc {
	ctx, cancel := context.WithCancel(x.t.Context())
	go func() {
		done, err := x.desk.Take(ctx, who, model)
		if err != nil {
			return
		}
		x.mu.Lock()
		x.order = append(x.order, name)
		x.done[name] = done
		x.mu.Unlock()
	}()
	synctest.Wait()
	return cancel
}

func (x *trial) end(names ...string) {
	x.t.Helper()
	for _, name := range names {
		x.mu.Lock()
		done := x.done[name]
		x.mu.Unlock()
		if done == nil {
			x.t.Fatalf("%s had no turn: %v", name, x.order)
		}
		done()
		done() // the second time does nothing
		synctest.Wait()
	}
}

func (x *trial) had(want string) {
	x.t.Helper()
	x.mu.Lock()
	defer x.mu.Unlock()
	if got := strings.Join(x.order, " "); got != want {
		x.t.Errorf("turns: %s\nwanted: %s", got, want)
	}
}

func try(t *testing.T, does func(x *trial)) {
	synctest.Test(t, func(t *testing.T) { does(&trial{t: t, done: map[string]func(){}}) })
}

func TestTheProgramThatAsksMuchDoesntKeepTheOthersWaiting(t *testing.T) {
	try(t, func(x *trial) {
		for i := 1; i <= 8; i++ {
			x.ask(fmt.Sprintf("big%d", i), "big", "m")
		}
		x.ask("small1", "small", "m")
		x.ask("small2", "small", "m")
		x.ask("other1", "other", "m")
		x.had("big1 big2 big3") // one place stays for the person
		x.end("big1", "big2", "big3")
		x.had("big1 big2 big3 small1 other1 big4")
		x.end("small1", "other1", "big4")
		x.had("big1 big2 big3 small1 other1 big4 small2 big5 big6")
	})
}

func TestThePersonNeverWaitsForAProgram(t *testing.T) {
	try(t, func(x *trial) {
		for i := 1; i <= 10; i++ {
			x.ask(fmt.Sprintf("p%d", i), "p", "m")
		}
		x.ask("me", Person, "m")
		x.ask("me2", Person, "m")
		x.had("p1 p2 p3 me me2")
	})
}

// The model is changed only when nothing is being written, and the request for
// another one has its turn although new ones keep coming.
func TestAnotherModelWaitsAndHasItsTurn(t *testing.T) {
	try(t, func(x *trial) {
		x.ask("a1", "a", "m")
		x.ask("b1", "b", "n")
		x.ask("a2", "a", "m")
		x.had("a1 a2")
		time.Sleep(PatienceForModel)
		x.ask("a3", "a", "m")
		x.had("a1 a2")
		x.end("a1")
		x.had("a1 a2")
		x.end("a2")
		x.had("a1 a2 b1")
		x.end("b1")
		x.had("a1 a2 b1 a3")
	})
}

func TestThePersonsModelComesAfterAShortTime(t *testing.T) {
	try(t, func(x *trial) {
		x.ask("p1", "p", "m")
		x.ask("me", Person, "n")
		x.ask("p2", "p", "m") // no program begins any more
		x.had("p1")
		time.Sleep(Grace - time.Second)
		synctest.Wait()
		x.had("p1")
		time.Sleep(time.Second)
		synctest.Wait()
		x.had("p1 me")
		x.end("p1") // its answer was ended by the change
		x.had("p1 me")
		x.end("me")
		x.had("p1 me p2")
	})
	try(t, func(x *trial) { // and at once when the answer ends before
		x.ask("p1", "p", "m")
		x.ask("me", Person, "n")
		x.end("p1")
		x.had("p1 me")
	})
}

func TestTheModelThatIsThereGoesFirstWhenNobodyIsAtIt(t *testing.T) {
	try(t, func(x *trial) {
		x.ask("a1", "a", "m")
		x.ask("b1", "b", "n")
		x.ask("c1", "c", "m")
		x.ask("c2", "c", "m")
		x.ask("c3", "c", "m")
		x.end("a1", "c1", "c2")
		x.had("a1 c1 c2 c3")
		x.end("c3")
		x.had("a1 c1 c2 c3 b1")
	})
}

func TestTooManyOfOneProgram(t *testing.T) {
	try(t, func(x *trial) {
		for i := range Places - 1 + MostWaiting {
			x.ask(fmt.Sprint(i), "p", "m")
		}
		if _, err := x.desk.Take(t.Context(), "p", "m"); !errors.Is(err, ErrTooMany) {
			t.Error(err)
		}
		x.ask("other", "q", "m") // only that program is refused
		x.end("0")
		x.had("0 1 2 other")
	})
}

func TestWhoeverGoesAwayLeavesNothing(t *testing.T) {
	try(t, func(x *trial) {
		x.ask("a1", "a", "m")
		gone := x.ask("b1", "b", "n")
		time.Sleep(PatienceForModel)
		x.ask("a2", "a", "m")
		x.had("a1")
		gone() // it kept a2 waiting
		synctest.Wait()
		x.had("a1 a2")
		x.end("a1", "a2")
		if d := &x.desk; d.persons+d.programs+len(d.waiting)+len(d.last)+len(d.runs) != 0 {
			t.Errorf("left: %+v", d)
		}
	})
}

// Many at once, for the race detector: everybody has a turn, never two models
// at a time, and never too many programs.
func TestEverybodyHasATurn(t *testing.T) { synctest.Test(t, everybody) }

func everybody(t *testing.T) {
	var d Desk
	var mu sync.Mutex
	now, most := map[string]int{}, 0
	var all sync.WaitGroup
	for i := range 20 {
		all.Go(func() {
			who, model := fmt.Sprint("p", i%5), fmt.Sprint("m", i%2)
			for range 25 {
				done, err := d.Take(t.Context(), who, model)
				if err != nil {
					t.Error(err)
					return
				}
				mu.Lock()
				now[model]++
				most = max(most, now["m0"]+now["m1"])
				if now["m0"] > 0 && now["m1"] > 0 {
					t.Error("two models at a time")
				}
				mu.Unlock()
				time.Sleep(time.Second)
				mu.Lock()
				now[model]--
				mu.Unlock()
				done()
			}
		})
	}
	all.Wait()
	if most != Places-1 {
		t.Errorf("%d programs at a time", most)
	}
}
