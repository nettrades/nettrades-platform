//go:build unix

package updater

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

const digest = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

var (
	// 02:30 local time, in the default window.
	night     = time.Date(2027, 3, 10, 2, 30, 0, 0, time.Local)
	published = night.AddDate(0, 0, -2)
)

// fake is a Platform whose version counts as healthy unless it is in broken.
type fake struct {
	root    string
	broken  map[string]bool // versions that don't pass the gate
	noStart map[string]bool // versions whose services don't start
	failing string          // the call that fails
	images  []string
	calls   []string
	removed []string
	onUp    func()
	free    int64
	console func(report []byte) ([]byte, error)
}

func (f *fake) version() string {
	raw, _ := os.ReadFile(filepath.Join(f.root, "VERSION"))
	return strings.TrimSpace(string(raw))
}

func (f *fake) call(name string) error {
	f.calls = append(f.calls, name)
	if f.failing == strings.Fields(name)[0] {
		return errors.New(name + " failed")
	}
	return nil
}

func (f *fake) Healthy(context.Context) error {
	if err := f.call("gate " + f.version()); err != nil {
		return err
	}
	if f.broken[f.version()] {
		return errors.New("a check failed")
	}
	return nil
}
func (f *fake) Backup(context.Context) (string, error) { return "/backups/1.tar.gz", f.call("backup") }
func (f *fake) Services(_ context.Context, tree string) ([]string, error) {
	if tree == f.root {
		return []string{"api", "old"}, nil
	}
	return []string{"api", "new"}, nil
}
func (f *fake) Images(context.Context, string, []string) ([]string, error) { return f.images, nil }
func (f *fake) Pull(_ context.Context, image string) error                 { return f.call("pull " + image) }
func (f *fake) Up(_ context.Context, services []string) error {
	if f.onUp != nil {
		f.onUp()
	}
	if err := f.call("up " + f.version() + " " + strings.Join(services, ",")); err != nil {
		return err
	}
	if f.noStart[f.version()] {
		return errors.New("a service didn't start")
	}
	return nil
}
func (f *fake) RemoveImage(_ context.Context, image string) error {
	f.removed = append(f.removed, image)
	return nil
}
func (f *fake) Console(_ context.Context, report []byte) ([]byte, error) {
	if f.console == nil {
		return nil, errors.New("langgraph-server doesn't run")
	}
	return f.console(report)
}
func (f *fake) FreeBytes(context.Context) (int64, error) { return f.free, f.call("space") }

type fixture struct {
	*Updater
	t     *testing.T
	fake  *fake
	feed  string
	log   *bytes.Buffer
	sign  ed25519.PrivateKey
	clock time.Time
	// What the feed's list says, by major version.
	offers map[int]Offer
}

func newFixture(t *testing.T) *fixture {
	t.Helper()
	public, private, err := ed25519.GenerateKey(nil)
	if err != nil {
		t.Fatal(err)
	}
	der, err := x509.MarshalPKIXPublicKey(public)
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	root := filepath.Join(dir, "nettrades")
	for name, content := range files("1.0.0", "old") {
		write(t, filepath.Join(root, name), content)
	}
	write(t, filepath.Join(root, "deploy/docker/.env"), "SECRET=1\n")
	write(t, filepath.Join(root, "deploy/docker/dynamo-data/models/m.gguf"), "model")

	f := &fixture{t: t, feed: filepath.Join(dir, "feed"), log: &bytes.Buffer{}, sign: private, clock: night}
	f.fake = &fake{root: root, broken: map[string]bool{}, noStart: map[string]bool{},
		images: []string{"example.org/api:9@" + digest}, free: 100 << 30}
	f.Updater = New(root, filepath.Join(dir, "state"), DefaultPolicy(), Folder(f.feed), f.log)
	f.Platform = f.fake
	f.GateTime, f.GatePause = 0, time.Millisecond
	f.key = string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: der}))
	f.now = func() time.Time { return f.clock }
	return f
}

// files of a version: "same" doesn't change, "both" does, and only/<extra>
// exists in this version alone.
func files(version, extra string) map[string]string {
	m := map[string]string{
		"VERSION":                     version + "\n",
		"scripts/same.sh":             "same",
		"deploy/docker/both.yaml":     "both " + version,
		"deploy/docker/only/" + extra: version,
	}
	names := []string{filesList}
	for name := range m {
		names = append(names, name)
	}
	slices.Sort(names)
	m[filesList] = strings.Join(names, "\n") + "\n"
	return m
}

func write(t *testing.T, name, content string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(name), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(name, []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}
}

func archive(t *testing.T, headers []tar.Header, content map[string]string) []byte {
	t.Helper()
	var buf bytes.Buffer
	gz := gzip.NewWriter(&buf)
	tw := tar.NewWriter(gz)
	for name, text := range content {
		headers = append(headers, tar.Header{Name: name, Typeflag: tar.TypeReg, Mode: 0o644, Size: int64(len(text))})
	}
	for _, h := range headers {
		if err := tw.WriteHeader(&h); err != nil {
			t.Fatal(err)
		}
		if _, err := tw.Write([]byte(content[h.Name])); err != nil {
			t.Fatal(err)
		}
	}
	if err := errors.Join(tw.Close(), gz.Close()); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

// publish puts a signed release into the feed.
func (f *fixture) publish(version string, change func(*Manifest)) {
	f.publishBundle(version, archive(f.t, nil, files(version, "new")), change)
}

func (f *fixture) publishBundle(version string, bundle []byte, change func(*Manifest)) {
	f.t.Helper()
	sum := sha256.Sum256(bundle)
	m := Manifest{Format: 1, Version: version, Channel: ChannelStable, Published: published,
		MinFromVersion: "1.0.0", DiskBytes: 1 << 30, Images: []string{"example.org/api@" + digest},
		Bundle: Bundle{Name: "nettrades-coordinator-" + version + ".tar.gz", SHA256: hex.EncodeToString(sum[:]), Size: int64(len(bundle))}}
	if change != nil {
		change(&m)
	}
	raw, err := json.Marshal(m)
	if err != nil {
		f.t.Fatal(err)
	}
	dir := filepath.Join(f.feed, "v"+version)
	write(f.t, filepath.Join(dir, ManifestName), string(raw))
	write(f.t, filepath.Join(dir, SignatureName), base64.StdEncoding.EncodeToString(ed25519.Sign(f.sign, append([]byte(signedPrefix), raw...))))
	write(f.t, filepath.Join(dir, m.Bundle.Name), string(bundle))
	f.offer(version, 100)
}

// offer puts a version in the list of the feed, one for each major version.
func (f *fixture) offer(version string, percent int) {
	v, err := ParseVersion(version)
	if err != nil {
		f.t.Fatal(err)
	}
	if f.offers == nil {
		f.offers = map[int]Offer{}
	}
	f.offers[v.Major()] = Offer{Version: version, Percent: percent}
	var list struct {
		Releases []Offer `json:"releases"`
	}
	for _, o := range f.offers {
		list.Releases = append(list.Releases, o)
	}
	raw, err := json.Marshal(list)
	if err != nil {
		f.t.Fatal(err)
	}
	write(f.t, filepath.Join(f.feed, "coordinator-stable.json"), string(raw))
}

// snapshot is every file below a folder with its content.
func snapshot(t *testing.T, dir string) map[string]string {
	t.Helper()
	all := map[string]string{}
	err := filepath.WalkDir(dir, func(name string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		raw, err := os.ReadFile(name)
		rel, _ := filepath.Rel(dir, name)
		all[rel] = string(raw)
		return err
	})
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		t.Fatal(err)
	}
	return all
}

func same(a, b map[string]string) bool {
	if len(a) != len(b) {
		return false
	}
	for name, text := range a {
		if other, ok := b[name]; !ok || other != text {
			return false
		}
	}
	return true
}

func (f *fixture) last() Attempt {
	f.t.Helper()
	h, err := f.store.history(1)
	if err != nil || len(h) != 1 {
		f.t.Fatalf("history: %v %v", h, err)
	}
	return h[0]
}

func TestAnUpdateReplacesFilesAndServices(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	if err := f.Run(t.Context()); err != nil {
		t.Fatal(err)
	}
	want := files("1.1.0", "new")
	want["deploy/docker/.env"] = "SECRET=1\n"
	want["deploy/docker/dynamo-data/models/m.gguf"] = "model"
	if got := snapshot(t, f.Root); !same(got, want) {
		t.Fatalf("files after the update: %v", got)
	}
	calls := strings.Join(f.fake.calls, "; ")
	if calls != "space; gate 1.0.0; pull example.org/api:9@"+digest+"; backup; up 1.1.0 api,new; gate 1.1.0" {
		t.Fatalf("calls: %s", calls)
	}
	if a := f.last(); a.Result != ResultInstalled || a.From != "1.0.0" || a.To != "1.1.0" || a.Backup != "/backups/1.tar.gz" || a.ByHand {
		t.Fatalf("%+v", a)
	}
	// Installed once.
	f.fake.calls = nil
	if err := f.Run(t.Context()); err != nil || len(f.fake.calls) != 0 {
		t.Fatalf("second run: %v %v", err, f.fake.calls)
	}
}

func TestABrokenVersionGoesBack(t *testing.T) {
	for name, breakIt := range map[string]func(*fake){
		"gate":     func(p *fake) { p.broken["1.1.0"] = true },
		"services": func(p *fake) { p.noStart["1.1.0"] = true },
	} {
		t.Run(name, func(t *testing.T) {
			f := newFixture(t)
			before := snapshot(t, f.Root)
			f.publish("1.1.0", nil)
			breakIt(f.fake)
			if err := f.Run(t.Context()); err == nil {
				t.Fatal("a failed update is an error")
			}
			if after := snapshot(t, f.Root); !same(before, after) {
				t.Fatalf("files: %v", after)
			}
			end := f.fake.calls[len(f.fake.calls)-2:]
			if end[0] != "up 1.0.0 api,old" || end[1] != "gate 1.0.0" {
				t.Fatalf("calls: %v", f.fake.calls)
			}
			if a := f.last(); a.Result != ResultWentBack || a.Reason == "" {
				t.Fatalf("%+v", a)
			}
		})
	}
}

func TestAFailedVersionIsTriedOnThreeNights(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	f.fake.broken["1.1.0"] = true
	tries := func() (n int) {
		for _, c := range f.fake.calls {
			if strings.HasPrefix(c, "up 1.1.0") {
				n++
			}
		}
		return n
	}
	for day, want := range []int{1, 2, 3, 3, 3} {
		f.clock = night.AddDate(0, 0, day)
		_ = f.Run(t.Context())
		f.clock = f.clock.Add(30 * time.Minute) // the timer again, the same night
		_ = f.Run(t.Context())
		if tries() != want {
			t.Fatalf("night %d: %d tries, want %d", day+1, tries(), want)
		}
	}
	// A newer version starts afresh.
	f.publish("1.1.1", nil)
	f.clock = f.clock.Add(30 * time.Minute)
	if err := f.Run(t.Context()); err != nil || f.fake.version() != "1.1.1" {
		t.Fatalf("%v, installed %s", err, f.fake.version())
	}
}

func TestNothingChangesWhenTheUpdateCannotStart(t *testing.T) {
	bad := func(change func(f *fixture)) func(f *fixture) {
		return func(f *fixture) { f.publish("1.1.0", nil); change(f) }
	}
	manifest := func(f *fixture) string { return filepath.Join(f.feed, "v1.1.0", ManifestName) }
	replace := func(f *fixture, name, from, to string) {
		raw, err := os.ReadFile(name)
		if err != nil || !bytes.Contains(raw, []byte(from)) {
			f.t.Fatalf("%s has no %q: %v", name, from, err)
		}
		write(f.t, name, strings.Replace(string(raw), from, to, 1))
	}
	content := func(version string) map[string]string { return files(version, "new") }
	for name, c := range map[string]struct {
		prepare func(f *fixture)
		want    string
	}{
		"changed description": {bad(func(f *fixture) { replace(f, manifest(f), "1.0.0", "0.9.0") }), "not from NETTRADES"},
		"another key": {bad(func(f *fixture) {
			_, f.sign, _ = ed25519.GenerateKey(nil)
			f.publish("1.1.0", nil)
		}), "not from NETTRADES"},
		"no signature": {bad(func(f *fixture) { _ = os.Remove(filepath.Join(f.feed, "v1.1.0", SignatureName)) }), "no such file"},
		"an older release under a newer name": {func(f *fixture) {
			f.publish("1.0.5", nil)
			if err := os.Rename(filepath.Join(f.feed, "v1.0.5"), filepath.Join(f.feed, "v1.1.0")); err != nil {
				f.t.Fatal(err)
			}
			f.offer("1.1.0", 100)
		}, "got 1.0.5"},
		"no key built in": {bad(func(f *fixture) { f.key = "" }), "no key"},
		"changed bundle": {bad(func(f *fixture) {
			replace(f, filepath.Join(f.feed, "v1.1.0", "nettrades-coordinator-1.1.0.tar.gz"), "\x1f\x8b", "\x1f\x8c")
		}), "not the one that was signed"},
		"longer bundle": {bad(func(f *fixture) {
			b := filepath.Join(f.feed, "v1.1.0", "nettrades-coordinator-1.1.0.tar.gz")
			raw, _ := os.ReadFile(b)
			write(f.t, b, string(raw)+"more")
		}), "not the one that was signed"},
		"unnamed image": {bad(func(f *fixture) { f.fake.images = []string{"example.org/other@" + digest} }), "doesn't name"},
		"image by name": {bad(func(f *fixture) { f.fake.images = []string{"example.org/api:9"} }), "doesn't name"},
		"no download":   {bad(func(f *fixture) { f.fake.failing = "pull" }), "pull"},
		"no backup":     {bad(func(f *fixture) { f.fake.failing = "backup" }), "backup"},
		"full disk":     {bad(func(f *fixture) { f.fake.free = 5 << 30 }), "free"},
		"unhealthy now": {bad(func(f *fixture) { f.fake.broken["1.0.0"] = true }), "not healthy now"},
		"wrong version": {func(f *fixture) { f.publishBundle("1.1.0", archive(f.t, nil, content("1.2.0")), nil) }, "not version 1.1.0"},
		"unlisted file": {func(f *fixture) {
			c := content("1.1.0")
			c["scripts/extra.sh"] = "x"
			f.publishBundle("1.1.0", archive(f.t, nil, c), nil)
		}, "list of files"},
		"way out": {func(f *fixture) {
			f.publishBundle("1.1.0", archive(f.t, nil, map[string]string{"../../x": "x"}), nil)
		}, "wrong name"},
		"absolute name": {func(f *fixture) {
			f.publishBundle("1.1.0", archive(f.t, nil, map[string]string{"/etc/x": "x"}), nil)
		}, "wrong name"},
		"link": {func(f *fixture) {
			f.publishBundle("1.1.0", archive(f.t, []tar.Header{{Name: "a", Typeflag: tar.TypeSymlink, Linkname: "/etc"}}, nil), nil)
		}, "something else than files"},
		"the installation's own file": {func(f *fixture) {
			f.publishBundle("1.1.0", archive(f.t, nil, map[string]string{"deploy/docker/.env": "x"}), nil)
		}, "belongs to the installation"},
		"folder in the way": {bad(func(f *fixture) {
			if err := os.Mkdir(filepath.Join(f.Root, "deploy/docker/only/new"), 0o755); err != nil {
				f.t.Fatal(err)
			}
		}), "not a plain file"},
	} {
		t.Run(name, func(t *testing.T) {
			f := newFixture(t)
			c.prepare(f)
			before := snapshot(t, f.Root)
			err := f.Run(t.Context())
			if err == nil || !strings.Contains(err.Error(), c.want) {
				t.Fatalf("error %v, want %q", err, c.want)
			}
			if after := snapshot(t, f.Root); !same(before, after) {
				t.Fatalf("files: %v", after)
			}
			for _, call := range f.fake.calls {
				if strings.HasPrefix(call, "up") {
					t.Fatalf("services were touched: %v", f.fake.calls)
				}
			}
			st, err := f.store.load()
			if err != nil || st.Phase != phaseNone || len(st.Failures) != 0 {
				t.Fatalf("%+v %v", st, err)
			}
		})
	}
}

func TestAPowerCutAtAnyMomentIsUndone(t *testing.T) {
	// The process dies while the new services start: everything after that
	// moment is missing, and the state is what the disk has.
	f := newFixture(t)
	before := snapshot(t, f.Root)
	f.publish("1.1.0", nil)
	died := errors.New("power cut")
	func() {
		defer func() {
			if r := recover(); r != died {
				t.Fatalf("expected the power cut, got %v", r)
			}
		}()
		f.fake.onUp = func() { panic(died) }
		_ = f.Run(t.Context())
	}()
	f.fake.onUp = nil

	// Also when only a part of the files had been replaced.
	if err := os.Remove(filepath.Join(f.Root, "deploy/docker/only/new")); err != nil {
		t.Fatal(err)
	}
	write(t, filepath.Join(f.Root, "deploy/docker/both.yaml"), "half of it")
	g := *f.Updater // a new process
	if err := g.Recover(t.Context()); err != nil {
		t.Fatal(err)
	}
	if after := snapshot(t, f.Root); !same(before, after) {
		t.Fatalf("files: %v", after)
	}
	if a := f.last(); a.Result != ResultWentBack {
		t.Fatalf("%+v", a)
	}
	st, err := f.store.load()
	if err != nil || st.Phase != phaseNone || st.Failures["1.1.0"] != 1 {
		t.Fatalf("%+v %v", st, err)
	}
	// Nothing left to undo.
	f.fake.calls = nil
	if err := g.Recover(t.Context()); err != nil || len(f.fake.calls) != 0 {
		t.Fatalf("%v %v", err, f.fake.calls)
	}
}

func TestAStopDuringTheUpdateIsUndoneAtTheNextStart(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	ctx, stop := context.WithCancel(t.Context())
	f.fake.onUp = stop
	f.fake.failing = "up"
	if err := f.Run(ctx); err == nil || !strings.Contains(err.Error(), "stopped") {
		t.Fatal(err)
	}
	// Nothing more is touched now: the computer is going down.
	if st, err := f.store.load(); err != nil || st.Phase != phaseReplacing {
		t.Fatalf("%+v %v", st, err)
	}
	if last := f.fake.calls[len(f.fake.calls)-1]; !strings.HasPrefix(last, "up 1.1.0") {
		t.Fatalf("calls: %v", f.fake.calls)
	}
	f.fake.onUp, f.fake.failing = nil, ""
	if err := f.Recover(t.Context()); err != nil || f.fake.version() != "1.0.0" {
		t.Fatalf("%v, installed %s", err, f.fake.version())
	}
}

func TestWhenThePreviousVersionDoesNotStartEither(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	f.fake.noStart["1.1.0"], f.fake.noStart["1.0.0"] = true, true
	if err := f.Run(t.Context()); err == nil {
		t.Fatal("no error")
	}
	if a := f.last(); a.Result != ResultStuck {
		t.Fatalf("%+v", a)
	}
	if !strings.Contains(f.log.String(), "/backups/1.tar.gz") {
		t.Fatalf("the log doesn't name the backup: %s", f.log)
	}
	// Not at every run of the timer: each try starts all the services.
	calls := len(f.fake.calls)
	f.clock = f.clock.Add(5 * time.Minute)
	if err := f.Run(t.Context()); err != nil || len(f.fake.calls) != calls {
		t.Fatalf("%v %v", err, f.fake.calls[calls:])
	}
	// Tried again, without a new line in the history each time.
	f.clock = f.clock.Add(30 * time.Minute)
	_ = f.Run(t.Context())
	if len(f.fake.calls) == calls {
		t.Fatal("not tried again")
	}
	if h, _ := f.store.history(9); len(h) != 1 {
		t.Fatalf("%+v", h)
	}
	delete(f.fake.noStart, "1.0.0")
	if err := f.Recover(t.Context()); err != nil {
		t.Fatal(err)
	}
	if a := f.last(); a.Result != ResultWentBack {
		t.Fatalf("%+v", a)
	}
}

func TestADryRunChangesNothing(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	dir := filepath.Dir(f.Root)
	before := snapshot(t, dir)
	if err := f.Plan(t.Context(), false); err != nil {
		t.Fatal(err)
	}
	if !same(before, snapshot(t, dir)) {
		t.Fatal("a file changed")
	}
	if got := strings.Join(f.fake.calls, "; "); got != "space" {
		t.Fatalf("calls: %s", got)
	}
	if !strings.Contains(f.log.String(), "Nothing was changed") || !strings.Contains(f.log.String(), "1.1.0") {
		t.Fatal(f.log)
	}
}

func TestTheTimerLooksOnceADayAndInstallsInTheWindow(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	f.clock = time.Date(2027, 3, 10, 14, 0, 0, 0, time.Local)
	if err := f.Run(t.Context()); err != nil || f.fake.version() != "1.0.0" {
		t.Fatalf("%v, installed %s", err, f.fake.version())
	}
	if !strings.Contains(f.log.String(), "between 02:00 and 04:00") {
		t.Fatal(f.log)
	}
	f.log.Reset()
	f.clock = f.clock.Add(30 * time.Minute)
	if err := f.Run(t.Context()); err != nil || f.log.Len() != 0 {
		t.Fatalf("%v %s", err, f.log)
	}
	f.clock = f.clock.Add(12 * time.Hour)
	if err := f.Run(t.Context()); err != nil || f.fake.version() != "1.1.0" {
		t.Fatalf("%v, installed %s", err, f.fake.version())
	}
}

func TestAPersonDoesNotWaitForWindowDelayOrRollout(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	f.offer("1.1.0", 0)
	f.Policy.DeferDays, f.Policy.Automatic = 30, false
	f.clock = time.Date(2027, 3, 10, 14, 0, 0, 0, time.Local)
	if err := f.Upgrade(t.Context(), false); err != nil || f.fake.version() != "1.1.0" {
		t.Fatalf("%v, installed %s", err, f.fake.version())
	}
	if !f.last().ByHand {
		t.Fatal("not recorded as started by a person")
	}
	if err := f.Upgrade(t.Context(), false); err != nil {
		t.Fatalf("nothing to do is no error: %v", err)
	}
}

func TestAPersonCanGoBackAndTheVersionDoesNotReturn(t *testing.T) {
	f := newFixture(t)
	before := snapshot(t, f.Root)
	f.publish("1.1.0", nil)
	if err := f.Run(t.Context()); err != nil {
		t.Fatal(err)
	}
	if err := f.Rollback(t.Context(), "ada"); err != nil {
		t.Fatal(err)
	}
	if !same(before, snapshot(t, f.Root)) {
		t.Fatal("files differ")
	}
	f.clock = night.AddDate(0, 0, 5)
	if err := f.Run(t.Context()); err != nil || f.fake.version() != "1.0.0" {
		t.Fatalf("%v, installed %s", err, f.fake.version())
	}
	if err := f.Rollback(t.Context(), "ada"); err == nil {
		t.Fatal("there is nothing to go back to")
	}
}

func TestThereIsNoWayBackToFilesThatAreGone(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	if err := f.Run(t.Context()); err != nil {
		t.Fatal(err)
	}
	// The next update makes room for its own copy, and then can't start.
	f.publish("1.2.0", nil)
	if err := os.Remove(filepath.Join(f.Root, "scripts/same.sh")); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(f.Root, "scripts/same.sh"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := f.Upgrade(t.Context(), false); err == nil {
		t.Fatal("the update started")
	}
	if err := f.Rollback(t.Context(), "ada"); err == nil || !strings.Contains(err.Error(), "no previous version") {
		t.Fatal(err)
	}
}

func TestOnlyOneUpdateAtATime(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	_, release, err := f.open(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	if err := f.Run(t.Context()); err == nil || !strings.Contains(err.Error(), "another update") {
		t.Fatal(err)
	}
	release()
	if err := f.Run(t.Context()); err != nil {
		t.Fatal(err)
	}
}

func TestACheckoutOfTheSourceIsLeftAlone(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	write(t, filepath.Join(f.Root, ".git", "HEAD"), "ref")
	if err := f.Upgrade(t.Context(), false); err == nil || !strings.Contains(err.Error(), "git") {
		t.Fatal(err)
	}
}

func TestImagesOfOldVersionsAreRemoved(t *testing.T) {
	f := newFixture(t)
	image := func(n string) string { return "example.org/api@sha256:" + strings.Repeat(n, 64) }
	for i, version := range []string{"1.1.0", "1.2.0", "1.3.0"} {
		f.fake.images = []string{image(fmt.Sprint(i + 1))}
		f.publish(version, func(m *Manifest) { m.Images = []string{image(fmt.Sprint(i + 1)), "example.org/db@" + digest} })
		if err := f.Upgrade(t.Context(), false); err != nil {
			t.Fatal(err)
		}
	}
	// 1.2.0 is the way back; the database's image is in every version.
	if !slices.Equal(f.fake.removed, []string{image("1")}) {
		t.Fatalf("removed %v", f.fake.removed)
	}
}

func TestTheOrganisationsOwnEngineImage(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	write(t, filepath.Join(f.Root, "deploy/docker/.env"), "LLAMA_CPP_IMAGE=registry.example/engine:7\nOTHER=registry.example/x:1\n")
	f.fake.images = append(f.fake.images, "registry.example/engine:7")
	if err := f.Run(t.Context()); err != nil {
		t.Fatal(err)
	}
	f.publish("1.2.0", nil)
	f.fake.images = append(f.fake.images, "registry.example/x:1")
	if err := f.Upgrade(t.Context(), false); err == nil {
		t.Fatal("only the engine's image can be the organisation's own")
	}
}

// #602: a new major version waits for an administrator, and everything else
// goes on by itself.
func TestANewMajorVersionWaitsForAnAdministrator(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	f.publish("2.0.0", func(m *Manifest) { m.Changes = []string{"Sign-in looks different."} })
	run := func(want string) *State {
		t.Helper()
		if err := f.Run(t.Context()); err != nil {
			t.Fatal(err)
		}
		if got := f.fake.version(); got != want {
			t.Fatalf("installed %s, want %s", got, want)
		}
		st, err := f.store.load()
		if err != nil {
			t.Fatal(err)
		}
		return st
	}
	if st := run("1.1.0"); st.Next == nil || st.Next.Version != "2.0.0" || len(st.Next.Changes) != 1 || !strings.Contains(st.Next.Result, "administrator") {
		t.Fatalf("%+v", st.Next)
	}
	// Security updates of the installed version keep coming meanwhile.
	f.clock = f.clock.AddDate(0, 0, 1)
	f.publish("1.1.1", func(m *Manifest) { m.Security = true })
	run("1.1.1")

	// Only what is there can be approved.
	if err := f.Approve(t.Context(), 3, "ada"); err == nil {
		t.Fatal("version 3 doesn't exist")
	}
	// By day: approved, and installed in the next night.
	f.clock = f.clock.Add(10 * time.Hour)
	if err := f.Approve(t.Context(), 2, "ada"); err != nil {
		t.Fatal(err)
	}
	if st := run("1.1.1"); st.Approval == nil || st.Approval.By != "ada" || st.Approval.Major != 2 || st.Next.Result != "an administrator approved it" {
		t.Fatalf("%+v %+v", st.Approval, st.Next)
	}
	// Taken back, the night passes without it; then approved again.
	if err := f.Withdraw(t.Context(), "ada"); err != nil {
		t.Fatal(err)
	}
	if err := f.Withdraw(t.Context(), "ada"); err == nil {
		t.Fatal("nothing was approved any more")
	}
	f.clock = night.AddDate(0, 0, 2)
	run("1.1.1")
	if err := f.Approve(t.Context(), 2, "ada"); err != nil {
		t.Fatal(err)
	}
	// Neither the delay nor the share counts for what a person approved.
	f.Policy.DeferDays = 30
	f.offer("2.0.0", 1)
	if st := run("2.0.0"); st.Approval != nil || st.Next != nil {
		t.Fatalf("the approval was for this version only: %+v %+v", st.Approval, st.Next)
	}
	f.Policy.DeferDays = 0
	// The next one waits again.
	f.clock = f.clock.AddDate(0, 0, 1)
	f.publish("2.0.1", nil)
	f.publish("3.0.0", nil)
	run("2.0.1")
}

func TestAPausedMajorVersionIsNotInstalledAlthoughItIsApproved(t *testing.T) {
	f := newFixture(t)
	f.publish("2.0.0", nil)
	if err := f.Approve(t.Context(), 2, "ada"); err != nil {
		t.Fatal(err)
	}
	f.offer("2.0.0", 0)
	if err := f.Run(t.Context()); err != nil || f.fake.version() != "1.0.0" {
		t.Fatal(err, f.fake.version())
	}
}

// Trouble with the new major version never holds back the installed one.
func TestAWrongMajorVersionDoesNotStopTheUpdates(t *testing.T) {
	for name, breakIt := range map[string]func(*fixture){
		"signature":      func(f *fixture) { write(f.t, filepath.Join(f.feed, "v2.0.0", SignatureName), "bad") },
		"missing":        func(f *fixture) { _ = os.RemoveAll(filepath.Join(f.feed, "v2.0.0")) },
		"a step between": func(f *fixture) { f.publish("2.0.0", func(m *Manifest) { m.MinFromVersion = "1.9.0" }) },
	} {
		t.Run(name, func(t *testing.T) {
			f := newFixture(t)
			f.publish("1.1.0", nil)
			f.publish("2.0.0", nil)
			breakIt(f)
			if err := f.Run(t.Context()); err != nil || f.fake.version() != "1.1.0" {
				t.Fatal(err, f.fake.version())
			}
			if err := f.Approve(t.Context(), 2, "ada"); err == nil {
				t.Fatal("it can't be installed, so there is nothing to approve")
			}
		})
	}
}

// After three nights without success the installed version gets its updates.
func TestAnApprovedMajorVersionThatFailsLetsTheOthersThrough(t *testing.T) {
	f := newFixture(t)
	f.publish("2.0.0", nil)
	f.fake.broken["2.0.0"] = true
	if err := f.Approve(t.Context(), 2, "ada"); err != nil {
		t.Fatal(err)
	}
	for day := range maxFailures {
		f.clock = night.AddDate(0, 0, day)
		if err := f.Run(t.Context()); err == nil || f.fake.version() != "1.0.0" {
			t.Fatal(day, err, f.fake.version())
		}
	}
	f.publish("1.1.0", nil)
	f.clock = night.AddDate(0, 0, maxFailures)
	if err := f.Run(t.Context()); err != nil || f.fake.version() != "1.1.0" {
		t.Fatal(err, f.fake.version())
	}
}

func TestUpgradeByHandAsksForTheMajorVersion(t *testing.T) {
	f := newFixture(t)
	f.publish("1.1.0", nil)
	f.publish("2.0.0", func(m *Manifest) { m.Changes = []string{"Sign-in looks different."} })
	if err := f.Upgrade(t.Context(), false); err != nil || f.fake.version() != "1.1.0" {
		t.Fatal(err, f.fake.version())
	}
	if text := f.log.String(); !strings.Contains(text, "Sign-in looks different.") || !strings.Contains(text, "upgrade --major") {
		t.Fatal(text)
	}
	if err := f.Plan(t.Context(), true); err != nil || f.fake.version() != "1.1.0" || !strings.Contains(f.log.String(), "Newest:    2.0.0") {
		t.Fatal(err, f.log.String())
	}
	if err := f.Upgrade(t.Context(), true); err != nil || f.fake.version() != "2.0.0" {
		t.Fatal(err, f.fake.version())
	}
	if err := f.Upgrade(t.Context(), true); err == nil {
		t.Fatal("there is no version 3")
	}
}

// The policy file is an administrator's decision too.
func TestAPinnedMajorVersionNeedsNoOtherApproval(t *testing.T) {
	f := newFixture(t)
	f.publish("2.0.0", nil)
	f.Policy.Pin = "2.0.0"
	if err := f.Run(t.Context()); err != nil || f.fake.version() != "2.0.0" {
		t.Fatal(err, f.fake.version())
	}
}

func TestTheListOfReleases(t *testing.T) {
	read := func(text string) ([]Offer, error) {
		dir := t.TempDir()
		write(t, filepath.Join(dir, "coordinator-stable.json"), text)
		return Folder(dir).Offers(t.Context(), ChannelStable)
	}
	got, err := read(`{"releases":[{"version":"1.9.1","percent":100},{"version":"2.0.3","percent":5}]}`)
	if err != nil || len(got) != 2 || got[0].Version != "2.0.3" {
		t.Fatal(got, err)
	}
	for _, bad := range []string{`{}`, `{"releases":[]}`, `[]`, `{"releases":[{"version":"1.0","percent":1}]}`, `{"releases":[{"version":"1.0.0","percent":101}]}`,
		`{"releases":[{"version":"1.0.0","percent":1},{"version":"1.2.0","percent":1}]}`, strings.Repeat(" ", 17<<10)} {
		if _, err := read(bad); err == nil {
			t.Errorf("%.60q was accepted", bad)
		}
	}
}

func TestWhatChangesCanBeShown(t *testing.T) {
	f := newFixture(t)
	for _, bad := range [][]string{{""}, {"a\nb"}, {"\x1b[2J"}, {strings.Repeat("a", 501)}, make([]string, 21)} {
		f.publish("2.0.0", func(m *Manifest) { m.Changes = bad })
		if err := f.Approve(t.Context(), 2, "ada"); err == nil {
			t.Errorf("%.40q was accepted", bad)
		}
	}
}
