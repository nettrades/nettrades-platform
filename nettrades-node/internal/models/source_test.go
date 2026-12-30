package models

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
)

// shelf is a Coordinator whose models are on a site.
type shelf struct {
	*site
	away atomic.Bool
	none atomic.Bool
}

func (s *shelf) List(context.Context) ([]coordlink.Model, error) {
	if s.away.Load() {
		return nil, errors.New("the Coordinator didn't answer")
	}
	if s.none.Load() {
		return nil, nil
	}
	return []coordlink.Model{{SHA256: sum("other")}, {SHA256: sum(s.body), Filename: "m.gguf"}}, nil
}

func (s *shelf) File(ctx context.Context, sha256 string, start int64) (*http.Response, error) {
	if sha256 != sum(s.body) {
		return nil, errors.New("another model was asked for")
	}
	r, _ := http.NewRequestWithContext(ctx, "GET", s.URL, nil)
	if start > 0 {
		r.Header.Set("Range", fmt.Sprintf("bytes=%d-", start))
	}
	return s.Client().Do(r)
}

// both is a downloader with a Coordinator and the internet, which have the
// same model.
func both(t *testing.T, internet bool, coordinator ...step) (d *Downloader, c *shelf, web *site) {
	t.Helper()
	body := strings.Repeat("model ", 5000)
	web = newSite(t, body)
	c = &shelf{site: newSite(t, body, coordinator...)}
	d = quick(web, t.TempDir())
	d.Coordinator = c
	d.Internet = func() bool { return internet }
	return d, c, web
}

func TestTheCoordinatorComesFirst(t *testing.T) {
	d, c, web := both(t, true, breaks(9000))
	j := waitJob(t, d, start(t, d, web.request()).ID)
	if j.State != StateDone || j.From != FromCoordinator || file(t, d.Dir, "m.gguf") != web.body {
		t.Fatalf("%+v", j)
	}
	if len(web.asked()) != 0 || strings.Join(c.asked(), ",") != ",bytes=9000-" {
		t.Fatalf("the internet was asked %q, the Coordinator %q", web.asked(), c.asked())
	}
}

func TestTheInternetHelpsWhenItIsAllowed(t *testing.T) {
	d, c, web := both(t, true)
	c.none.Store(true)
	if j := waitJob(t, d, start(t, d, web.request()).ID); j.State != StateDone || j.From != "127.0.0.1" {
		t.Fatalf("%+v", j)
	}
	// The Coordinator goes away in the middle: the download goes on elsewhere.
	d, c, web = both(t, true, func(w http.ResponseWriter, r *http.Request, body string) bool {
		c.away.Store(true)
		return breaks(9000)(w, r, body)
	})
	if j := waitJob(t, d, start(t, d, web.request()).ID); j.State != StateDone || file(t, d.Dir, "m.gguf") != web.body {
		t.Fatalf("%+v", j)
	}
	if strings.Join(web.asked(), ",") != "bytes=9000-" {
		t.Fatalf("the internet was asked %q", web.asked())
	}
}

func TestNothingComesFromTheInternetWhenItIsNotAllowed(t *testing.T) {
	d, c, web := both(t, false)
	c.none.Store(true)
	j := waitJob(t, d, start(t, d, web.request()).ID)
	if j.State != StateFailed || !strings.Contains(j.Error, "doesn't have this model") {
		t.Fatalf("not there: %+v", j)
	}
	c.none.Store(false)
	c.away.Store(true)
	j = waitJob(t, d, start(t, d, web.request()).ID)
	if j.State != StateFailed || !strings.Contains(j.Error, "didn't answer") || !j.Resumable {
		t.Fatalf("away: %+v", j)
	}
	// Continued when it is back.
	c.away.Store(false)
	if _, err := d.Resume(context.Background(), j.ID); err != nil {
		t.Fatal(err)
	}
	if j = waitJob(t, d, j.ID); j.State != StateDone {
		t.Fatalf("back: %+v", j)
	}
	d.Coordinator = nil
	r := web.request()
	r.Filename = "n.gguf"
	if j = waitJob(t, d, start(t, d, r).ID); j.State != StateFailed || !strings.Contains(j.Error, "only from its Coordinator") {
		t.Fatalf("no link: %+v", j)
	}
	if n := len(web.asked()); n != 0 {
		t.Fatalf("the internet was asked %d times", n)
	}
}

func TestAskedForFromTheCoordinatorOnly(t *testing.T) {
	d, c, web := both(t, true, breaks(9000))
	d.timing.maxTries = 1
	r := Request{Filename: "m.gguf", SHA256: sum(web.body), Coordinator: true}
	j := waitJob(t, d, start(t, d, r).ID)
	if j.State != StateFailed || j.From != FromCoordinator {
		t.Fatalf("%+v", j)
	}
	// Another run of the daemon still knows where it comes from.
	next := quick(web, d.Dir)
	next.Coordinator, next.Internet = c, d.Internet
	next.Recover()
	j = next.List()[0]
	if j.State != StatePaused || j.From != FromCoordinator || !j.Only {
		t.Fatalf("after a restart: %+v", j)
	}
	if _, err := next.Resume(context.Background(), j.ID); err != nil {
		t.Fatal(err)
	}
	if j = waitJob(t, next, j.ID); j.State != StateDone || file(t, d.Dir, "m.gguf") != web.body || len(web.asked()) != 0 {
		t.Fatalf("%+v, the internet was asked %q", j, web.asked())
	}
}

func TestWaitingForATurnIsNotAFailure(t *testing.T) {
	busy := answers(http.StatusServiceUnavailable, "Retry-After", "30")
	d, _, web := both(t, false, busy, busy, busy, busy, busy) // more than maxTries
	if j := waitJob(t, d, start(t, d, web.request()).ID); j.State != StateDone {
		t.Fatalf("%+v", j)
	}
}

func TestAWrongFileOfTheCoordinatorIsNotKept(t *testing.T) {
	d, _, web := both(t, false, func(w http.ResponseWriter, _ *http.Request, body string) bool {
		fmt.Fprint(w, strings.ToUpper(body))
		return true
	})
	j := waitJob(t, d, start(t, d, web.request()).ID)
	if j.State != StateFailed || !strings.Contains(j.Error, "sha256 mismatch") {
		t.Fatalf("%+v", j)
	}
	assertEmpty(t, d.Dir)
}

func TestWhatACoordinatorIsAskedWith(t *testing.T) {
	d, _, web := both(t, true)
	for name, r := range map[string]Request{
		"no checksum":        {Filename: "m.gguf", Coordinator: true, AllowUnverified: true},
		"an address as well": {Filename: "m.gguf", Coordinator: true, SHA256: sum("x"), URL: web.URL},
		"another folder":     {Filename: "../m.gguf", Coordinator: true, SHA256: sum("x")},
	} {
		if _, err := d.Start(context.Background(), r); err == nil {
			t.Errorf("%s: started", name)
		}
	}
	d.Coordinator = nil
	if _, err := d.Start(context.Background(), Request{Filename: "m.gguf", Coordinator: true, SHA256: sum("x")}); !errors.Is(err, ErrNoCoordinator) {
		t.Errorf("a NODE alone: %v", err)
	}
	// Without a checksum there is nothing to ask the Coordinator for.
	d, c, web := both(t, true)
	if j := waitJob(t, d, start(t, d, Request{URL: web.URL + "/m", Filename: "m.gguf", AllowUnverified: true}).ID); j.State != StateDone || len(c.asked()) != 0 {
		t.Errorf("%+v", j)
	}
}
