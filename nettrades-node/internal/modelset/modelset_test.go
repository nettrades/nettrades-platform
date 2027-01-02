package modelset

import (
	"errors"
	"math"
	"path/filepath"
	"slices"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

// #296: what a person chose for one model is kept, and becomes arguments of
// llama-server.

func of[T any](v T) *T { return &v }

func TestWhatIsChosenIsKeptAndForgotten(t *testing.T) {
	ctx, path := t.Context(), filepath.Join(t.TempDir(), "node.db")
	db, err := store.Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	s := &Store{DB: db}
	if got, err := s.Get(ctx, "a.gguf"); err != nil || got != (Settings{}) {
		t.Fatalf("nothing is chosen at first: %+v %v", got, err)
	}
	if err := s.Put(ctx, "a.gguf", Settings{ContextLength: of(8192), GraphicsCard: CardOff, Temperature: of(0.0)}); err != nil {
		t.Fatal(err)
	}
	// It is there after a restart.
	db.Close()
	if db, err = store.Open(ctx, path); err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	s.DB = db
	got, err := s.Get(ctx, "A.gguf") // the same file on Windows and macOS
	if err != nil || got.ContextLength == nil || *got.ContextLength != 8192 || got.GraphicsCard != CardOff || got.Temperature == nil || *got.Temperature != 0 {
		t.Fatalf("%+v %v", got, err)
	}
	if other, _ := s.Get(ctx, "b.gguf"); other != (Settings{}) {
		t.Fatalf("another model has its own: %+v", other)
	}
	// A choice replaces all of the earlier one.
	if err := s.Put(ctx, "a.gguf", Settings{Temperature: of(1.5)}); err != nil {
		t.Fatal(err)
	}
	if got, _ := s.Get(ctx, "a.gguf"); got.ContextLength != nil || got.GraphicsCard != "" || *got.Temperature != 1.5 {
		t.Fatalf("%+v", got)
	}
	// Nothing chosen leaves no row.
	if err := s.Put(ctx, "a.gguf", Settings{}); err != nil {
		t.Fatal(err)
	}
	var rows int
	if err := db.QueryRow(`SELECT count(*) FROM model_settings`).Scan(&rows); err != nil || rows != 0 {
		t.Fatalf("%d rows, %v", rows, err)
	}
}

func TestWithoutADatabaseNothingIsChosenAndNothingIsSaved(t *testing.T) {
	s := &Store{}
	if got, err := s.Get(t.Context(), "a.gguf"); err != nil || got != (Settings{}) {
		t.Fatalf("%+v %v", got, err)
	}
	if err := s.Put(t.Context(), "a.gguf", Settings{GraphicsCard: CardOff}); !errors.Is(err, ErrNoStore) {
		t.Fatalf("it must say that nothing was saved: %v", err)
	}
}

func TestOnlyValuesThatWorkCanBeChosen(t *testing.T) {
	l := ContextLimits(32768)
	if l != (Limits{4096, 32768}) || ContextLimits(0) != (Limits{4096, 1 << 20}) || ContextLimits(2048) != (Limits{2048, 2048}) {
		t.Fatalf("limits: %+v %+v %+v", l, ContextLimits(0), ContextLimits(2048))
	}
	for _, good := range []Settings{{}, {ContextLength: of(4096)}, {ContextLength: of(32768)}, {GraphicsCard: "off"}, {Temperature: of(0.0)}, {Temperature: of(2.0)}} {
		if err := good.Check(l); err != nil {
			t.Errorf("%+v: %v", good, err)
		}
	}
	for _, bad := range []Settings{{ContextLength: of(0)}, {ContextLength: of(4095)}, {ContextLength: of(32769)}, {GraphicsCard: "99"}, {Temperature: of(-0.1)}, {Temperature: of(2.1)}, {Temperature: of(math.NaN())}} {
		if err := bad.Check(l); !errors.Is(err, ErrInvalid) {
			t.Errorf("%+v: %v", bad, err)
		}
	}
}

func TestTheArgumentsSayOnlyWhatWasChosen(t *testing.T) {
	if args := (Settings{}).Args(); len(args) != 0 {
		t.Fatalf("%v", args)
	}
	args := Settings{ContextLength: of(16384), GraphicsCard: CardOff, Temperature: of(0.25)}.Args()
	if want := []string{"--ctx-size", "16384", "--n-gpu-layers", "0", "--temp", "0.25"}; !slices.Equal(args, want) {
		t.Fatalf("%v, want %v", args, want)
	}
}
