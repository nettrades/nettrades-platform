package main

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/admission"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gguf"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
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
