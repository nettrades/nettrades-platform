package main

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/admission"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gguf"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/modelset"
)

// #102: the daemon's memory check reads the engine arguments, the GPUs,
// free system memory and the model files, and asks internal/admission.

func TestEngineMemoryFromTheLlamaArguments(t *testing.T) {
	cases := []struct {
		args    []string
		offload bool
		reserve int64
	}{
		{[]string{"--fit", "on", "--fit-target", "1536", "--threads", "4"}, true, 1536},
		{[]string{"-ngl", "0", "--threads", "4"}, false, 1024},
		{[]string{"--n-gpu-layers", "0"}, false, 1024},
		{[]string{"--gpu-layers=0"}, false, 1024},
		{[]string{"-ngl", "99"}, true, 1024},
	}
	for _, c := range cases {
		off, res := engineMemoryArgs(c.args)
		if off != c.offload || res != c.reserve {
			t.Errorf("%v: offload %v reserve %d, want %v %d", c.args, off, res, c.offload, c.reserve)
		}
	}
}

func writeModel(t *testing.T, dir, name string, size int64) string {
	t.Helper()
	p := filepath.Join(dir, name)
	f, err := os.Create(p)
	if err != nil {
		t.Fatal(err)
	}
	if err := f.Truncate(size); err != nil {
		t.Fatal(err)
	}
	f.Close()
	return p
}

func TestTheDaemonsCheckUsesTheRealFigures(t *testing.T) {
	dir := t.TempDir()
	big := writeModel(t, dir, "big.gguf", 6<<30)
	small := writeModel(t, dir, "small.gguf", 1<<30)
	setting := admission.Balanced
	c := &memoryCheck{
		gpus: func(context.Context) gpu.Result {
			return gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", Index: 0, Name: "RTX", VRAMFreeMiB: 3072}}}
		},
		setting:   func() string { return setting },
		offload:   true,
		reserve:   1024,
		available: func() uint64 { return 4 << 30 },
		capBytes:  3 << 30,
		info: func(string) (gguf.Info, error) {
			// 512 MiB of KV cache at 4096 tokens, 1 GiB at the model's 8192.
			return gguf.Info{BlockCount: 32, EmbeddingLength: 4096, HeadCount: 32, HeadCountKV: 8, ContextLength: 8192}, nil
		},
	}
	// 2 GiB GPU + 3 GiB system = 5 GiB available; 6 GiB + 512 MiB needed.
	r := c.result(context.Background(), big, "")
	if r.Verdict != admission.Refused || r.AvailableBytes != 5<<30 || r.NeededBytes != 6<<30+512<<20 {
		t.Fatalf("%+v", r)
	}
	var ref *admission.RefusedError
	if err := c.admit(context.Background(), big, ""); !errors.As(err, &ref) {
		t.Fatalf("admit must refuse: %v", err)
	}
	// Swapping out the small model frees its weights and KV cache.
	r = c.result(context.Background(), big, small)
	if r.ReleasingBytes != 1<<30+512<<20 || r.Verdict == admission.Refused {
		t.Fatalf("swap: %+v", r)
	}
	// Its file for pictures counts too (#933).
	writeModel(t, dir, engine.PicturePart("small.gguf"), 1<<29)
	if r = c.result(context.Background(), small, ""); r.NeededBytes != 1<<30+512<<20+1<<29 {
		t.Fatalf("with pictures: %+v", r)
	}
	setting = admission.Off
	if err := c.admit(context.Background(), big, ""); err != nil {
		t.Fatalf("off: %v", err)
	}
	// A file that can't be read fails open.
	setting = admission.Balanced
	c.info = func(string) (gguf.Info, error) { return gguf.Info{}, gguf.ErrFormat }
	if r := c.result(context.Background(), big, ""); r.Verdict != admission.Refused || r.NeededBytes != 6<<30 {
		t.Fatalf("unreadable metadata: the file size still counts, without the KV cache: %+v", r)
	}
	if r := c.result(context.Background(), filepath.Join(dir, "missing.gguf"), ""); r.Verdict != admission.NotChecked {
		t.Fatalf("missing file: %+v", r)
	}
}

// #296: the check counts with what the person chose for the model. A context
// that was chosen isn't shortened, and a model that is kept off the graphics
// card needs system memory for all of it.
func TestTheCheckCountsWithWhatWasChosen(t *testing.T) {
	path := writeModel(t, t.TempDir(), "m.gguf", 2<<30)
	set := modelset.Settings{}
	c := &memoryCheck{
		gpus: func(context.Context) gpu.Result {
			return gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", Name: "RTX", VRAMFreeMiB: 3072}}}
		},
		setting: func() string { return admission.Balanced }, offload: true, reserve: 1024,
		available: func() uint64 { return 1 << 30 }, capBytes: 8 << 30,
		// 512 MiB of KV cache for each 4,096 tokens.
		info: func(string) (gguf.Info, error) {
			return gguf.Info{BlockCount: 32, EmbeddingLength: 4096, HeadCount: 32, HeadCountKV: 8, ContextLength: 32768}, nil
		},
		chosen: func(_ context.Context, model string) (modelset.Settings, error) {
			if model != "m.gguf" {
				t.Errorf("asked for %q", model)
			}
			return set, nil
		},
	}
	check := func(want string, needed uint64) {
		t.Helper()
		// 2 GiB on the card and 1 GiB beside it.
		if r := c.result(t.Context(), path, ""); r.Verdict != want || r.NeededBytes != needed {
			t.Fatalf("%+v, want %s with %d", r, want, needed)
		}
	}
	check(admission.ShorterContext, 2<<30+512<<20)
	short, long := 8192, 32768
	set.ContextLength = &short
	check(admission.Fits, 3<<30)
	set.ContextLength = &long // it would be started with all of it
	check(admission.Refused, 6<<30)
	set = modelset.Settings{GraphicsCard: modelset.CardOff}
	check(admission.Refused, 2<<30+512<<20)
}
