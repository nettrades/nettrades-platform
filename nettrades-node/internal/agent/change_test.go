package agent

import (
	"context"
	"encoding/json"
	"errors"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func prepared(t *testing.T, f Folder, path, content string) (*Change, error) {
	t.Helper()
	f.Changes = true
	raw, _ := json.Marshal(map[string]string{"path": path, "content": content})
	return prepareWrite([]Folder{f}, raw)
}

func inFile(t *testing.T, f Folder, name string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(f.Path, filepath.FromSlash(name)))
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

// alone: nothing was left beside the files.
func alone(t *testing.T, f Folder, n int) {
	t.Helper()
	all, err := os.ReadDir(f.Path)
	if err != nil || len(all) != n {
		t.Errorf("in the folder: %v %v", all, err)
	}
}

func TestWritingAFile(t *testing.T) {
	f := put(t, map[string]string{"a.txt": "one\ntwo and more\n", "win.txt": "\xef\xbb\xbfone\r\ntwo\r\n", "mixed.txt": "one\r\ntwo\n"})
	for _, c := range []struct {
		path, content, before, after, file string
		isNew                              bool
	}{
		{"work/new.txt", "x\r\ny\n", "", "x\ny\n", "x\ny\n", true},
		{"work/a.txt", "one", "one\ntwo and more\n", "one\n", "one\n", false},
		{"work/win.txt", "one\nthree\n", "one\ntwo\n", "one\nthree\n", "\xef\xbb\xbfone\r\nthree\r\n", false},
		{"work/mixed.txt", "one\n", "one\r\ntwo\n", "one\n", "one\n", false},
	} {
		change, err := prepared(t, f, c.path, c.content)
		if err != nil {
			t.Fatalf("%s: %v", c.path, err)
		}
		if change.Before != c.before || change.After != c.after || change.New != c.isNew || change.Path != c.path ||
			change.Place != filepath.Join(f.Path, strings.TrimPrefix(c.path, "work/")) || change.Runs {
			t.Errorf("%s: %+v", c.path, change)
		}
		if said, err := change.do(); err != nil || !strings.Contains(said, c.path) {
			t.Errorf("%s: %q %v", c.path, said, err)
		}
		if got := inFile(t, f, strings.TrimPrefix(c.path, "work/")); got != c.file {
			t.Errorf("%s has %q", c.path, got)
		}
	}
	alone(t, f, 4)
	if c, err := prepared(t, f, "work/a.txt", "one\n"); err != nil || !c.nothing() {
		t.Errorf("the same text: %+v %v", c, err)
	}
	for _, name := range []string{"work/x.BAT", "work/x.sh", "work/x.desktop"} {
		if c, err := prepared(t, f, name, "x"); err != nil || !c.Runs {
			t.Errorf("%s: %+v %v", name, c, err)
		}
	}
}

func TestWhatCantBeWritten(t *testing.T) {
	f := put(t, map[string]string{"sub/a.txt": "x", "latin.txt": "caf\xe9", "data.bin": "a\x00b", "long.txt": strings.Repeat("x", maxChange+1), ".env": "x"})
	outside := put(t, map[string]string{"secret.txt": "x"})
	names := []string{"work", "work/", "work/sub", "work/none/a.txt", "work/sub/a.txt/b.txt", "work/.env", "work/.new", "work/../a.txt", "/etc/passwd", "other/a.txt", "a.txt", "",
		"work/a.", "work/a ", "work/a:b", "work/a\u202etxt.exe", "work/a\nb", "work/latin.txt", "work/data.bin", "work/long.txt"}
	if runtime.GOOS != "windows" {
		for name, to := range map[string]string{"link.txt": filepath.Join(outside.Path, "secret.txt"), "gone.txt": filepath.Join(outside.Path, "none.txt"), "dir": outside.Path, "inside.txt": filepath.Join(f.Path, "sub", "a.txt")} {
			if err := os.Symlink(to, filepath.Join(f.Path, name)); err != nil {
				t.Fatal(err)
			}
		}
		names = append(names, "work/link.txt", "work/gone.txt", "work/dir/secret.txt", "work/dir/new.txt", "work/inside.txt")
	}
	for _, name := range names {
		if c, err := prepared(t, f, name, "y"); err == nil {
			t.Errorf("%q: %+v", name, c)
		} else if strings.Contains(err.Error(), f.Path) || strings.Contains(err.Error(), outside.Path) {
			t.Errorf("%q says where it is: %v", name, err)
		}
	}
	for _, content := range []string{strings.Repeat("y", maxChange+1), "a\x00"} {
		if _, err := prepared(t, f, "work/sub/a.txt", content); err == nil {
			t.Error("a text that can't be written")
		}
	}
	if _, err := prepareWrite([]Folder{f}, json.RawMessage(`{"path":"work/sub/a.txt","content":"y"}`)); err == nil || !strings.Contains(err.Error(), "hasn't allowed changes") {
		t.Errorf("a folder for reading only: %v", err)
	}
	if _, err := prepareWrite([]Folder{{Name: "work", Path: f.Path, Changes: true}}, json.RawMessage(`{"path":"work/sub/a.txt"}`)); err == nil {
		t.Error("without a text")
	}
}

// Between the question and the answer something else can change the file.
func TestTheFileIsntAsItWasShown(t *testing.T) {
	f := put(t, map[string]string{"a.txt": "one"})
	at := filepath.Join(f.Path, "a.txt")
	old, err := prepared(t, f, "work/a.txt", "two")
	if err != nil {
		t.Fatal(err)
	}
	fresh, err := prepared(t, f, "work/new.txt", "two")
	if err != nil {
		t.Fatal(err)
	}
	for name, text := range map[string]string{at: "ONE", filepath.Join(f.Path, "new.txt"): "mine"} {
		if err := os.WriteFile(name, []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	for _, c := range []*Change{old, fresh} {
		if _, err := c.do(); !errors.Is(err, errChanged) {
			t.Errorf("%s: %v", c.Path, err)
		}
	}
	if inFile(t, f, "a.txt") != "ONE" || inFile(t, f, "new.txt") != "mine" {
		t.Error("a file was written over")
	}
	if err := os.Remove(at); err != nil {
		t.Fatal(err)
	}
	if _, err := old.do(); !errors.Is(err, errChanged) {
		t.Errorf("a file that is gone: %v", err)
	}
	alone(t, f, 1)
}

// changing is a runner whose one folder may be changed.
func changing(t *testing.T, files map[string]string) *Runner {
	t.Helper()
	r := aRunner(t, files)
	r.Changes = func() error { return nil }
	r.Desk = NewDesk(t.Context())
	if err := r.Record.Change(t.Context(), []string{r.mustPath(t)}); err != nil {
		t.Fatal(err)
	}
	return r
}

// person answers every question with what answer says.
func person(t *testing.T, d *Desk, answer func(Question) bool) {
	t.Helper()
	d.Questions(t.Context(), 0, 0) // here before the run begins
	go func() {
		var version uint64
		var all []Question
		for t.Context().Err() == nil {
			version, all = d.Questions(t.Context(), version, time.Second)
			for _, q := range all {
				_ = d.Answer(q.ID, answer(q))
			}
		}
	}()
}

func decisions(t *testing.T, r *Runner) string {
	t.Helper()
	all, err := r.Record.Calls(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	var out []string
	for i := len(all) - 1; i >= 0; i-- {
		out = append(out, all[i].Decision)
	}
	return strings.Join(out, "|")
}

func writes(name, text string) string {
	raw, _ := json.Marshal(map[string]string{"path": name, "content": text})
	return calls("write_file", string(raw))
}

func TestAChangeWaitsForThePerson(t *testing.T) {
	r := changing(t, map[string]string{"a.txt": "one\n"})
	f := Folder{Path: r.mustPath(t)}
	name := folder(t, r)
	var asked atomic.Int32
	person(t, r.Desk, func(q Question) bool {
		asked.Add(1)
		if inFile(t, f, "a.txt") != "one\n" {
			t.Error("changed before the answer")
		}
		if q.Path != name+"/a.txt" || q.Before != "one\n" || q.After != "two\n" || q.Caller != "launcher" || q.Tool != "write_file" || q.New {
			t.Errorf("the question: %+v", q)
		}
		return true
	})
	e := anEngine(t, step{items: []string{writes(name+"/a.txt", "two\n")}}, step{items: []string{says("Done.")}})
	out, _ := ran(t, r, e, parsed(t, question+`}`))
	if out.Status != "completed" || out.Output[0].Status != "completed" || asked.Load() != 1 || inFile(t, f, "a.txt") != "two\n" || decisions(t, r) != "approved" {
		t.Errorf("%+v, %d questions, %s", out, asked.Load(), decisions(t, r))
	}
	if s := e.steps()[0]["instructions"].(string); !strings.Contains(s, "you can also write files") {
		t.Error(s)
	}
}

// After a no nothing is changed, and the run doesn't ask for anything else.
func TestThePersonSaysNo(t *testing.T) {
	r := changing(t, map[string]string{"a.txt": "one"})
	name := folder(t, r)
	var asked atomic.Int32
	person(t, r.Desk, func(Question) bool { asked.Add(1); return false })
	e := anEngine(t, step{items: []string{writes(name+"/a.txt", "two"), writes(name+"/b.txt", "two")}}, step{items: []string{writes(name+"/a.txt", "three")}}, step{items: []string{says("As you like.")}})
	out, _ := ran(t, r, e, parsed(t, question+`}`))
	if asked.Load() != 1 || out.Status != "completed" || *out.Output[0].Error != errNo.Error() || out.Output[2].Status != "failed" {
		t.Errorf("%d questions, %+v", asked.Load(), out)
	}
	f := Folder{Path: r.mustPath(t)}
	if alone(t, f, 1); inFile(t, f, "a.txt") != "one" || !strings.HasPrefix(decisions(t, r), "refused: the person said no") {
		t.Error(decisions(t, r))
	}
}

func TestNobodyAnswers(t *testing.T) {
	for name, c := range map[string]struct {
		here bool
		why  error
	}{"nobody there": {false, errNobody}, "no answer in time": {true, errLate}} {
		t.Run(name, func(t *testing.T) {
			r := changing(t, map[string]string{"a.txt": "one"})
			r.Desk.time = 1500 * time.Millisecond
			r.Desk.still = 100 * time.Millisecond
			if c.here {
				r.Desk.Questions(t.Context(), 0, 0)
			}
			e := anEngine(t, step{items: []string{writes(folder(t, r)+"/a.txt", "two")}}, step{items: []string{says("Not done.")}})
			// The time of the run is over sooner, but stands still meanwhile.
			req := parsed(t, question+`,"stream":true}`)
			req.limits.Seconds = 1
			_, w := ran(t, r, e, req)
			if out := w.Body.String(); !strings.Contains(out, "event: response.completed") || strings.Contains(out, ": waiting") != c.here {
				t.Error(out)
			}
			if inFile(t, Folder{Path: r.mustPath(t)}, "a.txt") != "one" || decisions(t, r) != "refused: "+c.why.Error() {
				t.Error(decisions(t, r))
			}
		})
	}
}

// Whoever asked has gone: the question goes too, and a late yes does nothing.
func TestTheCallerGoesWhileThePersonThinks(t *testing.T) {
	r := changing(t, map[string]string{"a.txt": "one"})
	e := anEngine(t, step{items: []string{writes(folder(t, r)+"/a.txt", "two")}})
	version, _ := r.Desk.Questions(t.Context(), 0, 0)
	ctx, stop := context.WithCancel(t.Context())
	over := make(chan struct{})
	go func() {
		r.Run(ctx, httptest.NewRecorder(), parsed(t, question+`}`), Engine{e.URL, "engine-key"}, "launcher")
		close(over)
	}()
	version, all := r.Desk.Questions(t.Context(), version, 10*time.Second)
	if len(all) != 1 {
		t.Fatal(all)
	}
	stop()
	<-over
	if _, left := r.Desk.Questions(t.Context(), version, 10*time.Second); len(left) != 0 {
		t.Error(left)
	}
	if err := r.Desk.Answer(all[0].ID, true); !errors.Is(err, ErrNoAnswer) {
		t.Error(err)
	}
	if inFile(t, Folder{Path: r.mustPath(t)}, "a.txt") != "one" || decisions(t, r) != "refused: "+errGone.Error() {
		t.Error(decisions(t, r))
	}
}

// The person says yes, but meanwhile something changed: what was shown isn't
// what would happen.
func TestAYesCountsForWhatWasShown(t *testing.T) {
	for name, meanwhile := range map[string]func(*testing.T, *Runner, string){
		"the file": func(t *testing.T, _ *Runner, dir string) {
			if err := os.WriteFile(filepath.Join(dir, "a.txt"), []byte("mine"), 0o600); err != nil {
				t.Error(err)
			}
		},
		"the folder": func(t *testing.T, r *Runner, _ string) {
			if err := r.Record.Change(context.Background(), nil); err != nil {
				t.Error(err)
			}
		},
		"the organisation": func(_ *testing.T, r *Runner, _ string) { r.Changes = func() error { return errors.New("no more") } },
	} {
		t.Run(name, func(t *testing.T) {
			r := changing(t, map[string]string{"a.txt": "one"})
			dir := r.mustPath(t)
			person(t, r.Desk, func(Question) bool { meanwhile(t, r, dir); return true })
			e := anEngine(t, step{items: []string{writes(folder(t, r)+"/a.txt", "two")}}, step{items: []string{says("Not done.")}})
			out, _ := ran(t, r, e, parsed(t, question+`}`))
			if out.Output[0].Status != "failed" || inFile(t, Folder{Path: dir}, "a.txt") == "two" || decisions(t, r) != "approved, but not possible any more" {
				t.Errorf("%+v %s", out, decisions(t, r))
			}
		})
	}
}

func TestTheToolIsOnlyThereWhereItMayBeUsed(t *testing.T) {
	r := changing(t, nil)
	offered := func(more string) string {
		e := anEngine(t, step{items: []string{says("x")}})
		ran(t, r, e, parsed(t, more))
		all, _ := json.Marshal(e.steps()[0])
		return string(all)
	}
	if !strings.Contains(offered(question+`}`), "write_file") {
		t.Error("not offered")
	}
	if strings.Contains(offered(`{"input":"x","tools":[{"type":"mcp","server_label":"nettrades","allowed_tools":["read_file"]}]}`), "write") {
		t.Error("offered to a request that only reads")
	}
	r.Changes = func() error { return errors.New("no") }
	if strings.Contains(offered(question+`}`), "write") {
		t.Error("offered where it isn't allowed")
	}
	// A model can ask for it all the same.
	e := anEngine(t, step{items: []string{writes(folder(t, r)+"/a.txt", "x")}}, step{items: []string{says("x")}})
	out, _ := ran(t, r, e, parsed(t, question+`}`))
	if alone(t, Folder{Path: r.mustPath(t)}, 0); out.Output[0].Status != "failed" {
		t.Errorf("%+v", out)
	}
}

func TestTheDesk(t *testing.T) {
	ctx, stop := context.WithCancel(t.Context())
	d := NewDesk(ctx)
	version, _ := d.Questions(ctx, 0, 0)
	done := make(chan error, maxWaiting)
	for range maxWaiting {
		go func() { done <- d.Ask(t.Context(), Question{}, func() {}) }()
	}
	for all := []Question(nil); len(all) < maxWaiting; {
		version, all = d.Questions(ctx, version, 10*time.Second)
	}
	if err := d.Ask(t.Context(), Question{}, func() {}); !errors.Is(err, errMany) {
		t.Error(err)
	}
	begun := time.Now()
	time.AfterFunc(100*time.Millisecond, stop) // the NODE stops
	d.Questions(t.Context(), version, 10*time.Second)
	for range maxWaiting {
		if err := <-done; !errors.Is(err, errGone) {
			t.Error(err)
		}
	}
	if took := time.Since(begun); took > 5*time.Second {
		t.Error(took)
	}
}

func TestFoldersThatMayBeChanged(t *testing.T) {
	r := aRunner(t, nil).Record
	first := Folder{}
	if all, err := r.Folders(t.Context()); err != nil || all[0].Changes {
		t.Fatalf("at first: %v %v", all, err)
	} else {
		first = all[0]
	}
	if err := r.Change(t.Context(), []string{first.Path}); err != nil {
		t.Fatal(err)
	}
	second := put(t, nil).Path
	if err := r.Choose(t.Context(), []string{first.Path, second}); err != nil {
		t.Fatal(err)
	}
	if err := r.Change(t.Context(), []string{second, t.TempDir()}); !errors.Is(err, ErrFolder) {
		t.Error(err)
	}
	if all, _ := r.Folders(t.Context()); len(all) != 2 || !all[0].Changes || all[1].Changes {
		t.Errorf("another folder came: %+v", all)
	}
	// Taken away and chosen again, it begins anew.
	for _, paths := range [][]string{{second}, {first.Path}} {
		if err := r.Choose(t.Context(), paths); err != nil {
			t.Fatal(err)
		}
	}
	if all, _ := r.Folders(t.Context()); len(all) != 1 || all[0].Changes {
		t.Errorf("chosen again: %+v", all)
	}
}
