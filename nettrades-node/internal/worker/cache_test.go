package worker

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

const plenty = 1 << 50

// shelf is a folder as the installer makes it, with parts as rpc-server writes
// them, and a daemon's folder of its own.
type shelf struct {
	t          *testing.T
	home, mine string
	free       int64
	logged     strings.Builder
}

func newShelf(t *testing.T) *shelf {
	s := &shelf{t: t, home: t.TempDir(), mine: t.TempDir(), free: plenty}
	if err := os.Mkdir(filepath.Join(s.home, "rpc"), 0o750); err != nil {
		t.Fatal(err)
	}
	return s
}

func (s *shelf) open(limit int64) *Cache {
	s.t.Helper()
	c, err := OpenCache(s.home, s.mine, limit, func(string) (int64, error) { return s.free, nil }, func(f string, a ...any) { fmt.Fprintf(&s.logged, f+"\n", a...) })
	if err != nil {
		s.t.Fatal(err)
	}
	s.t.Cleanup(func() { c.Close() })
	return c
}

// put writes a part, which was last used so long ago. The name is its checksum.
func (s *shelf) put(content string, ago time.Duration) string {
	s.t.Helper()
	sum, err := fnv1a(context.Background(), strings.NewReader(content))
	if err != nil {
		s.t.Fatal(err)
	}
	name := fmt.Sprintf("%016x", sum)
	s.write(name, content, ago)
	return name
}

func (s *shelf) write(name, content string, ago time.Duration) {
	s.t.Helper()
	path := filepath.Join(s.home, "rpc", name)
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		s.t.Fatal(err)
	}
	at := time.Now().Add(-ago)
	if err := os.Chtimes(path, at, at); err != nil {
		s.t.Fatal(err)
	}
}

func (s *shelf) has(names ...string) {
	s.t.Helper()
	entries, err := os.ReadDir(filepath.Join(s.home, "rpc"))
	if err != nil {
		s.t.Fatal(err)
	}
	got, want := map[string]bool{}, map[string]bool{}
	for _, e := range entries {
		got[e.Name()] = true
	}
	for _, n := range names {
		want[n] = true
	}
	if !reflect.DeepEqual(got, want) {
		s.t.Errorf("there is %v, want %v", got, want)
	}
}

// The checksum is the one of ggml-rpc.cpp: FNV-1a with 64 bits, whose values
// for these texts are published.
func TestTheChecksumIsThatOfRPCServer(t *testing.T) {
	for text, want := range map[string]uint64{"": 0xcbf29ce484222325, "a": 0xaf63dc4c8601ec8c, "foobar": 0x85944171f73967e8} {
		if got, err := fnv1a(context.Background(), strings.NewReader(text)); err != nil || got != want {
			t.Errorf("%q: %x %v, want %x", text, got, err, want)
		}
	}
	long := bytes.Repeat([]byte("0123456789abcdef"), 200_000) // more than one read
	byOne := uint64(0xcbf29ce484222325)
	for _, b := range long {
		byOne = (byOne ^ uint64(b)) * 0x100000001b3
	}
	if got, _ := fnv1a(context.Background(), bytes.NewReader(long)); got != byOne {
		t.Errorf("%x, want %x", got, byOne)
	}
}

// rpc-server would use half a part as if it were whole. So it is gone before
// rpc-server starts, however new it is.
func TestADamagedPartIsGoneBeforeTheStart(t *testing.T) {
	s := newShelf(t)
	whole := s.put("a whole part", 0)
	s.write("00000000000000aa", "half a pa", 0)
	if err := s.open(1000).Settle(context.Background()); err != nil {
		t.Fatal(err)
	}
	s.has(whole)
	if !strings.Contains(s.logged.String(), "00000000000000aa") {
		t.Errorf("nothing was said: %q", s.logged.String())
	}
	// Changed after it was found whole: read again, and gone.
	s.write(whole, "a whale part", time.Hour)
	if err := s.open(1000).Settle(context.Background()); err != nil {
		t.Fatal(err)
	}
	s.has()
}

// While rpc-server runs, a part that is still being written is left alone.
func TestAPartThatIsBeingWrittenIsLeftAlone(t *testing.T) {
	s := newShelf(t)
	c := s.open(1000)
	s.write("00000000000000aa", "the first half", 0)
	if err := c.look(context.Background(), settledAfter); err != nil {
		t.Fatal(err)
	}
	s.has("00000000000000aa")
	// Nothing more came: rpc-server ended, or the disk was full.
	s.write("00000000000000aa", "the first half", settledAfter+time.Second)
	if err := c.look(context.Background(), settledAfter); err != nil {
		t.Fatal(err)
	}
	s.has()
}

// A part is read once, not at every start: a worker has tens of GB of them.
func TestAWholePartIsReadOnce(t *testing.T) {
	s := newShelf(t)
	name := s.put("a whole part", time.Hour)
	if err := s.open(1000).Settle(context.Background()); err != nil {
		t.Fatal(err)
	}
	again := s.open(1000)
	if len(again.whole) != 1 || again.whole[name].Size != 12 {
		t.Fatalf("not remembered: %v", again.whole)
	}
	// A list that can't be read is no reason to trust a part.
	if err := os.WriteFile(filepath.Join(s.mine, "rpc-cache.json"), []byte("{"), 0o600); err != nil {
		t.Fatal(err)
	}
	if got := s.open(1000); len(got.whole) != 0 {
		t.Errorf("%v", got.whole)
	}
}

func TestWhatGoesFirst(t *testing.T) {
	s := newShelf(t)
	month := s.put("m", Unused+time.Hour)
	oldest := s.put(strings.Repeat("o", 40), 3*time.Hour)
	middle := s.put(strings.Repeat("i", 40), 2*time.Hour)
	newest := s.put(strings.Repeat("n", 40), time.Hour)
	_ = month
	if err := s.open(1000).Settle(context.Background()); err != nil {
		t.Fatal(err)
	}
	s.has(oldest, middle, newest) // there was room, but nobody used the first for a month
	if err := s.open(100).Settle(context.Background()); err != nil {
		t.Fatal(err)
	}
	s.has(middle, newest)
	// Another program fills the disk: the cache gives way.
	c := s.open(100)
	s.free = cacheReserve - 30
	if err := c.look(context.Background(), settledAfter); err != nil {
		t.Fatal(err)
	}
	s.has(newest)
	s.free += 40 // what was deleted
	if c.look(context.Background(), settledAfter); len(c.whole) != 1 {
		t.Errorf("what is gone is still listed: %v", c.whole)
	}
}

func TestNoCacheWithoutRoom(t *testing.T) {
	s := newShelf(t)
	free := func(n int64) func(string) (int64, error) { return func(string) (int64, error) { return n, nil } }
	if _, err := OpenCache(s.home, s.mine, 48<<30, free(cacheReserve+(23<<30)), t.Logf); err == nil || !strings.Contains(err.Error(), "no room") {
		t.Errorf("%v", err)
	}
	if c, err := OpenCache(s.home, s.mine, 48<<30, free(cacheReserve+(24<<30)), t.Logf); err == nil {
		c.Close()
	} else {
		t.Error(err)
	}
	if _, err := OpenCache(filepath.Join(s.home, "gone"), s.mine, 48<<30, free(plenty), t.Logf); err == nil {
		t.Error("without its folder")
	}
	unknown := func(string) (int64, error) { return 0, errors.New("no") }
	if _, err := OpenCache(s.home, s.mine, 48<<30, unknown, t.Logf); err == nil {
		t.Error("without knowing the free space")
	}
	procs := []Proc{{GPU: &gpu.Info{VRAMTotalMiB: 8192}}, {GPU: &gpu.Info{VRAMTotalMiB: 16384}}}
	if got := CacheLimit(procs); got != 48<<30 {
		t.Errorf("%d", got)
	}
}

func TestTheSmallestCardsAreLeftWhenMemoryIsShort(t *testing.T) {
	const gib = 1 << 30
	rig := func(kind string) (out []Device) {
		for i, mib := range []int64{12272, 8176, 12272, 8176, 12272, 12272} {
			out = append(out, Device{ID: fmt.Sprintf("%s%d", kind, i), TotalMiB: mib})
		}
		return out
	}
	ids := func(devs []Device) (out []string) {
		for _, d := range devs {
			out = append(out, d.ID)
		}
		return out
	}
	for name, c := range map[string]struct {
		devs      []Device
		ram       uint64
		use, left []string
	}{
		"enough":                 {rig("ROCm"), 32 * gib, []string{"ROCm0", "ROCm1", "ROCm2", "ROCm3", "ROCm4", "ROCm5"}, nil},
		"8 GB, compiled":         {rig("ROCm"), 8 * gib, []string{"ROCm0", "ROCm2", "ROCm4", "ROCm5"}, []string{"ROCm3", "ROCm1"}},
		"8 GB, ready-made":       {rig("Vulkan"), 8 * gib, []string{"Vulkan0", "Vulkan1", "Vulkan2", "Vulkan3", "Vulkan4", "Vulkan5"}, nil},
		"hardly any: still one":  {rig("CUDA"), gib / 2, []string{"CUDA0"}, []string{"CUDA3", "CUDA1", "CUDA5", "CUDA4", "CUDA2"}},
		"nobody knows how much":  {rig("CUDA"), 0, []string{"CUDA0", "CUDA1", "CUDA2", "CUDA3", "CUDA4", "CUDA5"}, nil},
		"no card, the processor": {nil, 8 * gib, nil, nil},
	} {
		use, left := FitMemory(c.devs, c.ram)
		if !reflect.DeepEqual(ids(use), c.use) || !reflect.DeepEqual(ids(left), c.left) {
			t.Errorf("%s: uses %v, leaves %v", name, ids(use), ids(left))
		}
	}
}
