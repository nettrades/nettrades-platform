package models

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

// site is a download site for one file. Each request is answered by the next
// step; after the last one the site behaves well.
type site struct {
	*httptest.Server
	body  string
	steps []step

	mu     sync.Mutex
	ranges []string // the Range header of each request
}

type step func(w http.ResponseWriter, r *http.Request, body string) (handled bool)

func newSite(t *testing.T, body string, steps ...step) *site {
	t.Helper()
	s := &site{body: body, steps: steps}
	s.Server = httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		n := len(s.ranges)
		s.ranges = append(s.ranges, r.Header.Get("Range"))
		s.mu.Unlock()
		if n < len(s.steps) && s.steps[n](w, r, body) {
			return
		}
		http.ServeContent(w, r, "", time.Time{}, strings.NewReader(body)) // ranges included
	}))
	t.Cleanup(s.Close)
	return s
}

func (s *site) asked() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.ranges...)
}

// send answers with n bytes of what was asked for and then runs after.
func send(n int, after func(r *http.Request)) step {
	return func(w http.ResponseWriter, r *http.Request, body string) bool {
		from := 0
		if _, err := fmt.Sscanf(r.Header.Get("Range"), "bytes=%d-", &from); err == nil {
			w.Header().Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", from, len(body)-1, len(body)))
			w.Header().Set("Content-Length", fmt.Sprint(len(body)-from))
			w.WriteHeader(http.StatusPartialContent)
		} else {
			w.Header().Set("Content-Length", fmt.Sprint(len(body)))
		}
		w.Write([]byte(body[from : from+n]))
		w.(http.Flusher).Flush()
		after(r)
		return true
	}
}

func drop(*http.Request)     { panic(http.ErrAbortHandler) } // the connection breaks
func silent(r *http.Request) { <-r.Context().Done() }        // open, but nothing comes
func breaks(n int) step      { return send(n, drop) }
func goesQuiet(n int) step   { return send(n, silent) }
func answers(code int, kv ...string) step {
	return func(w http.ResponseWriter, _ *http.Request, _ string) bool {
		for i := 0; i+1 < len(kv); i += 2 {
			w.Header().Set(kv[i], kv[i+1])
		}
		w.WriteHeader(code)
		return true
	}
}

// quick is a downloader for s with short waits.
func quick(s *site, dir string) *Downloader {
	d := NewDownloader(dir)
	d.Client = testClient(s.Server, portOf(s.Server))
	d.timing = timing{stall: 200 * time.Millisecond, backoff: []time.Duration{5 * time.Millisecond},
		maxTries: 3, maxWait: 50 * time.Millisecond, syncEvery: 1000}
	return d
}

func (s *site) request() Request {
	return Request{URL: s.URL + "/m", Filename: "m.gguf", SHA256: sum(s.body)}
}

func start(t *testing.T, d *Downloader, r Request) Job {
	t.Helper()
	j, err := d.Start(context.Background(), r)
	if err != nil {
		t.Fatal(err)
	}
	return j
}

// waitFor waits until j has at least n bytes.
func waitFor(t *testing.T, d *Downloader, id string, n int64) {
	t.Helper()
	for i := 0; i < 1000; i++ {
		if j, _ := d.Get(id); j.Downloaded >= n || j.State != StateRunning {
			return
		}
		time.Sleep(2 * time.Millisecond)
	}
	t.Fatalf("%d bytes never arrived", n)
}

func file(t *testing.T, dir, name string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil {
		return "missing"
	}
	return string(b)
}

func names(t *testing.T, dir string) string {
	t.Helper()
	ents, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	out := []string{}
	for _, e := range ents {
		out = append(out, e.Name())
	}
	return strings.Join(out, " ")
}

var model = strings.Repeat("0123456789", 1000) // 10,000 bytes

func TestALostConnectionContinuesWhereItWas(t *testing.T) {
	s := newSite(t, model, breaks(3000), goesQuiet(2500), answers(503), answers(429, "Retry-After", "0"))
	dir := t.TempDir()
	d := quick(s, dir)
	d.timing.maxTries = 4 // the quiet connection, 503 and 429 bring nothing after it
	j := waitJob(t, d, start(t, d, s.request()).ID)
	if j.State != StateDone || j.Downloaded != 10000 || j.Total != 10000 {
		t.Fatalf("%+v", j)
	}
	if got, want := fmt.Sprint(s.asked()), "[ bytes=3000- bytes=5500- bytes=5500- bytes=5500-]"; got != want {
		t.Errorf("asked for %s, want %s", got, want)
	}
	if file(t, dir, "m.gguf") != model || names(t, dir) != "m.gguf" {
		t.Errorf("left %q", names(t, dir))
	}
}

// A drive can need longer for its work than a silent connection is given. That
// says nothing about the connection: the site has sent everything, and one
// request must be enough.
func TestASlowDriveIsNotALostConnection(t *testing.T) {
	s := newSite(t, model)
	dir := t.TempDir()
	d := quick(s, dir)
	flushes := 0
	d.sync = func(f *os.File) error {
		flushes++
		time.Sleep(d.timing.stall + 50*time.Millisecond)
		return f.Sync()
	}
	j := waitJob(t, d, start(t, d, s.request()).ID)
	if j.State != StateDone || file(t, dir, "m.gguf") != model {
		t.Fatalf("%+v", j)
	}
	if flushes == 0 {
		t.Fatal("the drive was never slow")
	}
	if a := s.asked(); len(a) != 1 {
		t.Errorf("asked %d times: %v", len(a), a)
	}
}

func TestProgressCountsAsANewStart(t *testing.T) {
	// More lost connections than maxTries, but each brings something.
	s := newSite(t, model, breaks(1000), breaks(1000), breaks(1000), breaks(1000), breaks(1000), breaks(1000))
	d := quick(s, t.TempDir())
	if j := waitJob(t, d, start(t, d, s.request()).ID); j.State != StateDone {
		t.Fatalf("%+v", j)
	}
}

func TestGivingUpKeepsWhatArrived(t *testing.T) {
	s := newSite(t, model, breaks(4000), answers(502), answers(502), answers(502))
	dir := t.TempDir()
	d := quick(s, dir)
	j := waitJob(t, d, start(t, d, s.request()).ID)
	if j.State != StateFailed || !j.Resumable || j.Downloaded != 4000 || !strings.Contains(j.Error, "502") {
		t.Fatalf("%+v", j)
	}
	if names(t, dir) != "m.gguf.part m.gguf.part.json" {
		t.Fatalf("left %q", names(t, dir))
	}
	// Continue: the same download, from where it stopped.
	if r, err := d.Resume(context.Background(), j.ID); err != nil || r.State != StateRunning || r.Error != "" {
		t.Fatalf("%+v %v", r, err)
	}
	if j = waitJob(t, d, j.ID); j.State != StateDone || j.Resumable {
		t.Fatalf("%+v", j)
	}
	if a := s.asked(); a[len(a)-1] != "bytes=4000-" || file(t, dir, "m.gguf") != model {
		t.Errorf("asked %v", a)
	}
}

func TestPauseAndContinue(t *testing.T) {
	s := newSite(t, model, goesQuiet(2500))
	dir := t.TempDir()
	d := quick(s, dir)
	d.timing.stall = time.Minute
	j := start(t, d, s.request())
	waitFor(t, d, j.ID, 2500)
	p, err := d.Pause(context.Background(), j.ID)
	if err != nil || p.State != StatePaused || p.Phase != "" || !p.Resumable || p.Downloaded != 2500 || p.Error != "" {
		t.Fatalf("%+v %v", p, err)
	}
	if _, err := d.Pause(context.Background(), j.ID); !errors.Is(err, ErrNotRunning) {
		t.Errorf("pausing twice: %v", err)
	}
	if _, err := d.Resume(context.Background(), j.ID); err != nil {
		t.Fatal(err)
	}
	if j = waitJob(t, d, j.ID); j.State != StateDone || file(t, dir, "m.gguf") != model {
		t.Fatalf("%+v", j)
	}
	if got := fmt.Sprint(s.asked()); got != "[ bytes=2500-]" {
		t.Errorf("asked %s", got)
	}
}

func TestADownloadSurvivesTheDaemon(t *testing.T) {
	s := newSite(t, model, goesQuiet(2500))
	dir := t.TempDir()
	d := quick(s, dir)
	d.timing.stall = time.Minute
	ctx, stop := context.WithCancel(context.Background())
	j, err := d.Start(ctx, s.request())
	if err != nil {
		t.Fatal(err)
	}
	waitFor(t, d, j.ID, 2500)
	stop() // the daemon ends
	d.Wait()
	if j, _ = d.Get(j.ID); j.State != StatePaused {
		t.Fatalf("%+v", j)
	}

	again := quick(s, dir) // the daemon starts
	again.Recover()
	l := again.List()
	if len(l) != 1 || l[0].State != StatePaused || !l[0].Resumable || l[0].Filename != "m.gguf" ||
		l[0].Downloaded != 2500 || l[0].Total != 10000 || l[0].SHA256 != sum(model) || l[0].From != "127.0.0.1" {
		t.Fatalf("%+v", l)
	}
	if _, err := again.Resume(context.Background(), l[0].ID); err != nil {
		t.Fatal(err)
	}
	if j := waitJob(t, again, l[0].ID); j.State != StateDone || file(t, dir, "m.gguf") != model {
		t.Fatalf("%+v", j)
	}
	if got := fmt.Sprint(s.asked()); got != "[ bytes=2500-]" {
		t.Errorf("asked %s", got)
	}
}

func TestAnotherSiteContinuesTheSameFile(t *testing.T) {
	first := newSite(t, model, breaks(6000), answers(404))
	dir := t.TempDir()
	d := quick(first, dir)
	if j := waitJob(t, d, start(t, d, first.request()).ID); j.State != StateFailed || j.Downloaded != 6000 {
		t.Fatalf("%+v", j)
	}
	second := newSite(t, model)
	d.Client = testClient(second.Server, portOf(second.Server))
	j := start(t, d, second.request())
	if j.Downloaded != 6000 || j.Total != 10000 {
		t.Errorf("the first answer must show what is here: %+v", j)
	}
	if j = waitJob(t, d, j.ID); j.State != StateDone || file(t, dir, "m.gguf") != model {
		t.Fatalf("%+v", j)
	}
	if got := fmt.Sprint(second.asked()); got != "[bytes=6000-]" {
		t.Errorf("asked %s", got)
	}
	if l := d.List(); len(l) != 1 {
		t.Errorf("the first attempt must give way to the second: %+v", l)
	}
}

func TestAnotherFileWithTheSameNameStartsAgain(t *testing.T) {
	first := newSite(t, model, breaks(6000), answers(404))
	dir := t.TempDir()
	d := quick(first, dir)
	waitJob(t, d, start(t, d, first.request()).ID)
	other := newSite(t, strings.Repeat("another", 2000))
	d.Client = testClient(other.Server, portOf(other.Server))
	if j := waitJob(t, d, start(t, d, other.request()).ID); j.State != StateDone || file(t, dir, "m.gguf") != other.body {
		t.Fatalf("%+v", j)
	}
	if got := fmt.Sprint(other.asked()); got != "[]" {
		t.Errorf("asked %s", got)
	}
}

func TestASiteWithoutRangesStillEndsInTheRightFile(t *testing.T) {
	whole := func(w http.ResponseWriter, _ *http.Request, body string) bool {
		w.Write([]byte(body)) // 200, whatever was asked for
		return true
	}
	wrongPart := answers(206, "Content-Range", "bytes 0-9999/10000")
	otherSize := answers(206, "Content-Range", "bytes 4000-19999/20000")
	tooFar := answers(416, "Content-Range", "bytes */3000")
	for name, second := range map[string]step{"200": whole, "another part": wrongPart, "another size": otherSize, "shorter": tooFar} {
		t.Run(name, func(t *testing.T) {
			s := newSite(t, model, breaks(4000), second)
			dir := t.TempDir()
			d := quick(s, dir)
			j := waitJob(t, d, start(t, d, s.request()).ID)
			if j.State != StateDone || j.Downloaded != 10000 || file(t, dir, "m.gguf") != model {
				t.Fatalf("%+v", j)
			}
		})
	}
}

func TestACompletePartNeedsOnlyItsCheck(t *testing.T) {
	// Everything had arrived, but the daemon ended before the file got its name.
	s := newSite(t, model)
	dir := t.TempDir()
	put(t, dir, model, partMeta{Version: 1, SHA256: sum(model), Total: 10000, Safe: 10000})
	d := quick(s, dir)
	if j := waitJob(t, d, start(t, d, s.request()).ID); j.State != StateDone || file(t, dir, "m.gguf") != model {
		t.Fatalf("%+v", j)
	}
	if got := fmt.Sprint(s.asked()); got != "[bytes=10000-]" {
		t.Errorf("asked %s", got)
	}
}

func put(t *testing.T, dir, part string, m partMeta) {
	t.Helper()
	b, _ := json.Marshal(m)
	if os.WriteFile(filepath.Join(dir, "m.gguf.part"), []byte(part), 0o644) != nil ||
		os.WriteFile(filepath.Join(dir, "m.gguf.part.json"), b, 0o600) != nil {
		t.Fatal("cannot write the part")
	}
}

func TestOnlyWhatIsSafeOnTheDiskIsContinued(t *testing.T) {
	// After a power cut the file is longer than what was really written.
	s := newSite(t, model)
	dir := t.TempDir()
	put(t, dir, model[:3000]+strings.Repeat("\x00", 2000), partMeta{Version: 1, SHA256: sum(model), Total: 10000, Safe: 3000})
	d := quick(s, dir)
	if j := waitJob(t, d, start(t, d, s.request()).ID); j.State != StateDone || file(t, dir, "m.gguf") != model {
		t.Fatalf("%+v", j)
	}
	if got := fmt.Sprint(s.asked()); got != "[bytes=3000-]" {
		t.Errorf("asked %s", got)
	}
}

func TestAPartThatChangedOnTheDiskIsNoticed(t *testing.T) {
	s := newSite(t, model)
	dir := t.TempDir()
	put(t, dir, strings.Repeat("x", 3000), partMeta{Version: 1, SHA256: sum(model), Total: 10000, Safe: 3000})
	d := quick(s, dir)
	j := waitJob(t, d, start(t, d, s.request()).ID)
	if j.State != StateFailed || !strings.Contains(j.Error, "sha256 mismatch") || j.Downloaded != 0 {
		t.Fatalf("%+v", j)
	}
	assertEmpty(t, dir)
	// Trying again starts from the beginning, and works.
	if j = waitJob(t, d, start(t, d, s.request()).ID); j.State != StateDone || file(t, dir, "m.gguf") != model {
		t.Fatalf("%+v", j)
	}
}

func TestADownloadStaysInsideTheModelsDirectory(t *testing.T) {
	// The unfinished file, or its description, is a link to a file somewhere
	// else on this computer.
	for _, link := range []string{"m.gguf.part", "m.gguf.part.json"} {
		t.Run(link, func(t *testing.T) {
			s := newSite(t, model)
			dir, other := t.TempDir(), filepath.Join(t.TempDir(), "letter.txt")
			if err := os.WriteFile(other, []byte("Dear all"), 0o644); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(other, filepath.Join(dir, link)); err != nil {
				t.Skip("this computer doesn't let us make a link: ", err)
			}
			d := quick(s, dir)
			j := waitJob(t, d, start(t, d, s.request()).ID)
			if b, err := os.ReadFile(other); err != nil || string(b) != "Dear all" {
				t.Fatalf("the other file changed: %d bytes, %v (%+v)", len(b), err, j)
			}
			// Cancelling takes the link away, and then the download works.
			if err := d.Remove(context.Background(), j.ID); err != nil {
				t.Fatal(err)
			}
			os.Remove(filepath.Join(dir, "m.gguf"))
			if j := waitJob(t, d, start(t, d, s.request()).ID); j.State != StateDone || file(t, dir, "m.gguf") != model {
				t.Fatalf("%+v", j)
			}
			if b, err := os.ReadFile(other); err != nil || string(b) != "Dear all" {
				t.Fatalf("the other file changed: %d bytes, %v", len(b), err)
			}
		})
	}
}

func TestTheModelsDirectoryItselfCanBeALink(t *testing.T) {
	// Somebody keeps the models on another drive.
	s := newSite(t, model)
	dir, drive := filepath.Join(t.TempDir(), "models"), t.TempDir()
	if err := os.Symlink(drive, dir); err != nil {
		t.Skip("this computer doesn't let us make a link: ", err)
	}
	d := quick(s, dir)
	if j := waitJob(t, d, start(t, d, s.request()).ID); j.State != StateDone || file(t, drive, "m.gguf") != model {
		t.Fatalf("%+v", j)
	}
}

func TestTheDescriptionNeverClaimsMoreThanTheDiskHas(t *testing.T) {
	s := newSite(t, model, goesQuiet(4500))
	dir := t.TempDir()
	d := quick(s, dir)
	d.timing.stall = time.Minute
	j := start(t, d, s.request())
	waitFor(t, d, j.ID, 4500)
	root, err := os.OpenRoot(dir)
	if err != nil {
		t.Fatal(err)
	}
	defer root.Close()
	m, ok := readMeta(root, "m.gguf")
	if !ok || m.Safe < 1000 || m.Safe > 4500 || m.Total != 10000 {
		t.Fatalf("while it runs: %+v %v", m, ok)
	}
	if _, err := d.Pause(context.Background(), j.ID); err != nil {
		t.Fatal(err)
	}
	if m, _ = readMeta(root, "m.gguf"); m.Safe != 4500 {
		t.Fatalf("after a pause: %+v", m)
	}
	if fi, _ := os.Stat(filepath.Join(dir, "m.gguf.part.json")); fi.Mode().Perm()&0o077 != 0 && os.PathSeparator == '/' {
		t.Errorf("the description must be private: %v", fi.Mode())
	}
}

func TestAnAddressWithAQueryIsNotWrittenDown(t *testing.T) {
	s := newSite(t, model, breaks(4000), answers(404))
	dir := t.TempDir()
	d := quick(s, dir)
	r := s.request()
	r.URL += "?token=secret-value"
	if j := waitJob(t, d, start(t, d, r).ID); j.State != StateFailed || !j.Resumable {
		t.Fatalf("%+v", j)
	}
	if strings.Contains(file(t, dir, "m.gguf.part.json"), "secret-value") {
		t.Fatal("the query is on the disk")
	}
	again := quick(s, dir)
	again.Recover()
	if l := again.List(); len(l) != 1 || l[0].State != StateFailed || l[0].Resumable {
		t.Fatalf("without its address it can't be continued on its own: %+v", l)
	}
	// Started again, it continues from what is here.
	if j := waitJob(t, again, start(t, again, r).ID); j.State != StateDone {
		t.Fatalf("%+v", j)
	}
	if a := s.asked(); a[len(a)-1] != "bytes=4000-" {
		t.Errorf("asked %v", a)
	}
}

func TestRemoveStopsAndCleansUp(t *testing.T) {
	s := newSite(t, model, goesQuiet(2500), breaks(2500), answers(404))
	dir := t.TempDir()
	d := quick(s, dir)
	d.timing.stall = time.Minute
	j := start(t, d, s.request())
	waitFor(t, d, j.ID, 2500)
	if err := d.Remove(context.Background(), j.ID); err != nil { // running
		t.Fatal(err)
	}
	assertEmpty(t, dir)
	if _, ok := d.Get(j.ID); ok || len(d.List()) != 0 {
		t.Error("a removed download must not be listed")
	}
	if err := d.Remove(context.Background(), j.ID); !errors.Is(err, ErrNoSuchDownload) {
		t.Errorf("removing twice: %v", err)
	}
	j = waitJob(t, d, start(t, d, s.request()).ID) // failed, with a part
	if j.State != StateFailed || names(t, dir) == "" {
		t.Fatalf("%+v %q", j, names(t, dir))
	}
	if err := d.Remove(context.Background(), j.ID); err != nil {
		t.Fatal(err)
	}
	assertEmpty(t, dir)
	j = waitJob(t, d, start(t, d, s.request()).ID) // done: the model stays
	if err := d.Remove(context.Background(), j.ID); err != nil || file(t, dir, "m.gguf") != model {
		t.Fatalf("a finished model must stay: %v %q", err, names(t, dir))
	}
}

func TestAnUnverifiedDownloadIsNeverContinued(t *testing.T) {
	s := newSite(t, model, goesQuiet(2500), breaks(2500), answers(404))
	dir := t.TempDir()
	d := quick(s, dir)
	d.timing.stall = time.Minute
	r := Request{URL: s.URL, Filename: "m.gguf", AllowUnverified: true}
	j := start(t, d, r)
	waitFor(t, d, j.ID, 2500)
	if j, _ = d.Get(j.ID); j.Resumable {
		t.Errorf("%+v", j)
	}
	if _, err := d.Pause(context.Background(), j.ID); !errors.Is(err, ErrNotPausable) {
		t.Errorf("pause: %v", err)
	}
	if err := d.Remove(context.Background(), j.ID); err != nil {
		t.Fatal(err)
	}
	j = waitJob(t, d, start(t, d, r).ID)
	if j.State != StateFailed || j.Resumable {
		t.Fatalf("%+v", j)
	}
	if _, err := d.Resume(context.Background(), j.ID); !errors.Is(err, ErrNotResumable) {
		t.Errorf("resume: %v", err)
	}
	assertEmpty(t, dir)
}

func TestRecoverSortsOutWhatIsLeft(t *testing.T) {
	dir := t.TempDir()
	good, _ := json.Marshal(partMeta{Version: 1, SHA256: strings.Repeat("a", 64), URL: "https://huggingface.co/o/r/resolve/c/good.gguf", Total: 100, Safe: 5})
	for name, content := range map[string]string{
		"good.gguf.part": "1234567", "good.gguf.part.json": string(good),
		"old.gguf.part":         "from an older version",
		"broken.gguf.part":      "x",
		"broken.gguf.part.json": "{",
		"http.gguf.part":        "x",
		"http.gguf.part.json":   strings.Replace(string(good), "https:", "http:", 1),
		"alone.gguf.part.json":  string(good),
		"good.gguf.part.json.1": "being written",
		"ready.gguf":            "model",
		"ready.gguf.part":       "rest",
		"ready.gguf.part.json":  string(good),
		"notes.txt.part":        "not ours",
	} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	d := NewDownloader(dir)
	d.Recover()
	got := map[string]string{}
	for _, j := range d.List() {
		got[j.Filename] = fmt.Sprintf("%s resumable=%v %d/%d %s", j.State, j.Resumable, j.Downloaded, j.Total, j.From)
	}
	want := map[string]string{
		"good.gguf":   "paused resumable=true 5/100 huggingface.co",
		"old.gguf":    "failed resumable=false 21/-1 ",
		"broken.gguf": "failed resumable=false 1/-1 ",
		"http.gguf":   "failed resumable=false 1/-1 ",
	}
	if fmt.Sprint(got) != fmt.Sprint(want) {
		t.Errorf("got  %v\nwant %v", got, want)
	}
	left := names(t, dir)
	for _, gone := range []string{"alone.gguf.part.json", "good.gguf.part.json.1", "ready.gguf.part"} {
		if strings.Contains(left, gone) {
			t.Errorf("%s must be cleaned up", gone)
		}
	}
	if file(t, dir, "ready.gguf") != "model" || file(t, dir, "notes.txt.part") != "not ours" {
		t.Error("other files must stay")
	}
}

func TestRoomOnTheDrive(t *testing.T) {
	s := newSite(t, model)
	dir := t.TempDir()
	d := quick(s, dir)
	d.Reserve = 500
	d.FreeBytes = func(string) (int64, error) { return 10499, nil }
	j := waitJob(t, d, start(t, d, s.request()).ID)
	if j.State != StateFailed || !strings.Contains(j.Error, "not enough space on this drive") {
		t.Fatalf("%+v", j)
	}
	assertEmpty(t, dir)
	d.FreeBytes = func(string) (int64, error) { return 10500, nil }
	if j = waitJob(t, d, start(t, d, s.request()).ID); j.State != StateDone {
		t.Fatalf("%+v", j)
	}
	// Not known is not a reason to refuse.
	os.Remove(filepath.Join(dir, "m.gguf"))
	d.FreeBytes = func(string) (int64, error) { return 0, errors.New("no idea") }
	if j = waitJob(t, d, start(t, d, s.request()).ID); j.State != StateDone || d.Free() != -1 {
		t.Fatalf("%+v", j)
	}
	if n, err := freeBytes(dir); err != nil || n <= 0 {
		t.Errorf("the real drive: %d %v", n, err)
	}
}

func TestAnswersThatWontChangeEndTheDownload(t *testing.T) {
	for _, code := range []int{400, 401, 403, 404, 410, 416, 451, 501} {
		s := newSite(t, model, answers(code))
		d := quick(s, t.TempDir())
		j := waitJob(t, d, start(t, d, s.request()).ID)
		if j.State != StateFailed || len(s.asked()) != 1 || !strings.Contains(j.Error, fmt.Sprint(code)) {
			t.Errorf("%d: %+v after %d requests", code, j, len(s.asked()))
		}
	}
	// A certificate nobody vouches for: not tried again either.
	s := newSite(t, model)
	d := quick(s, t.TempDir())
	d.Client = NewClientWithGuard(func(string) error { return nil }, nil)
	began := time.Now()
	if j := waitJob(t, d, start(t, d, s.request()).ID); j.State != StateFailed || len(s.asked()) != 0 || time.Since(began) > 2*time.Second {
		t.Errorf("%+v", j)
	}
}

func TestWaitingSaysWhy(t *testing.T) {
	s := newSite(t, model, breaks(4000))
	d := quick(s, t.TempDir())
	d.timing.backoff = []time.Duration{time.Minute}
	j := start(t, d, s.request())
	for i := 0; i < 500; i++ {
		if j, _ = d.Get(j.ID); j.Phase == PhaseWaiting {
			break
		}
		time.Sleep(2 * time.Millisecond)
	}
	if j.State != StateRunning || j.Phase != PhaseWaiting || j.Error == "" || j.Downloaded != 4000 {
		t.Fatalf("%+v", j)
	}
	// Pausing doesn't wait for the next attempt.
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if j, err := d.Pause(ctx, j.ID); err != nil || j.State != StatePaused {
		t.Fatalf("%+v %v", j, err)
	}
}

func TestResumeRefusals(t *testing.T) {
	s := newSite(t, model, goesQuiet(2500))
	dir := t.TempDir()
	d := quick(s, dir)
	d.timing.stall = time.Minute
	if _, err := d.Resume(context.Background(), "nope"); !errors.Is(err, ErrNoSuchDownload) {
		t.Errorf("unknown: %v", err)
	}
	j := start(t, d, s.request())
	waitFor(t, d, j.ID, 2500)
	if _, err := d.Resume(context.Background(), j.ID); !errors.Is(err, ErrRunning) {
		t.Errorf("running: %v", err)
	}
	if _, err := d.Pause(context.Background(), j.ID); err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(dir, "m.gguf"), []byte("copied here by hand"), 0o644)
	if _, err := d.Resume(context.Background(), j.ID); err == nil || !strings.Contains(err.Error(), "already exists") {
		t.Errorf("the model is there now: %v", err)
	}
	if file(t, dir, "m.gguf") != "copied here by hand" {
		t.Error("a model must never be overwritten")
	}
}

func TestSpeedFallsWhenNothingArrives(t *testing.T) {
	t0 := time.Now()
	s := []sample{{t0, 0}, {t0.Add(time.Second), 1000}, {t0.Add(2 * time.Second), 2000}}
	for _, c := range []struct {
		after time.Duration
		want  int64
	}{{2 * time.Second, 1000}, {4 * time.Second, 500}, {20 * time.Second, 0}} {
		if got := speed(s, t0.Add(c.after)); got != c.want {
			t.Errorf("after %s: %d, want %d", c.after, got, c.want)
		}
	}
	if speed(nil, t0) != 0 || speed(s[:1], t0) != 0 {
		t.Error("one sample is no speed")
	}
}

func TestContentRange(t *testing.T) {
	for h, want := range map[string]string{
		"bytes 5-9/10": "5 10 true", "bytes 0-0/1": "0 1 true", "bytes 5-9/*": "5 -1 true",
		"bytes */10": "-1 10 false", "bytes */*": "-1 -1 false",
		"": "-1 -1 false", "bytes 5-9": "-1 -1 false", "items 5-9/10": "-1 -1 false",
		"bytes x-9/10": "-1 -1 false", "bytes -5-9/10": "-1 -1 false", "bytes 5-9/x": "-1 -1 false",
	} {
		if a, b, ok := contentRange(h); fmt.Sprint(a, b, ok) != want {
			t.Errorf("%q: %v %v %v, want %s", h, a, b, ok, want)
		}
	}
}
