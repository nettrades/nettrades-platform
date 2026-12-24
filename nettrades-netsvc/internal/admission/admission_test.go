package admission_test

import (
	"errors"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/admission"
)

const (
	MiB = uint64(1) << 20
	GiB = uint64(1) << 30
)

// base: one discrete 16 GiB GPU with 12 GiB free, 16 GiB of system memory
// free, an 8 GiB allowance, the 1024 MiB reserve.
func base() admission.Input {
	return admission.Input{
		Setting:         admission.Balanced,
		Offload:         true,
		GPUs:            []admission.GPU{{Name: "GPU 0", FreeMiB: 12 * 1024}},
		ReserveMiB:      1024,
		SystemFreeBytes: 16 * GiB,
		SystemCapBytes:  8 * GiB,
	}
}

func TestBalancedCountsGPUAboveTheReserveAndSystemMemoryUpToTheAllowance(t *testing.T) {
	in := base()
	in.ModelBytes = 18 * GiB // 11 GiB GPU + 8 GiB allowance = 19 GiB
	r := admission.Check(in)
	if r.Verdict != admission.Fits {
		t.Fatalf("18 GiB must fit in 11 GiB GPU + 8 GiB system: %+v", r)
	}
	if r.AvailableBytes != 19*GiB {
		t.Errorf("available = %d, want 19 GiB (one reserve, allowance caps system memory)", r.AvailableBytes)
	}
	in.ModelBytes = 20 * GiB
	if r := admission.Check(in); r.Verdict != admission.Refused {
		t.Fatalf("20 GiB must be refused: %+v", r)
	}
}

func TestOnlyOneReserveIsTaken(t *testing.T) {
	in := base()
	in.ModelBytes = 11 * GiB
	in.SystemFreeBytes, in.SystemCapBytes = 0, 0
	in.Setting = admission.Strict
	if r := admission.Check(in); r.Verdict != admission.Fits || r.AvailableBytes != 11*GiB {
		t.Fatalf("12 GiB free - 1024 MiB reserve = 11 GiB, nothing more taken: %+v", r)
	}
}

func TestSystemMemoryIsTheSmallerOfFreeAndTheAllowance(t *testing.T) {
	in := base()
	in.SystemFreeBytes = 3 * GiB // less than the 8 GiB allowance
	in.ModelBytes = 15 * GiB     // 11 + 3 = 14
	if r := admission.Check(in); r.Verdict != admission.Refused || r.AvailableBytes != 14*GiB {
		t.Fatalf("free system memory below the allowance must be what counts: %+v", r)
	}
}

func TestKVCacheAtTheMinimumContextIsNeeded(t *testing.T) {
	in := base()
	in.ModelBytes = 18 * GiB
	in.KVMinBytes = 2 * GiB // 20 > 19
	r := admission.Check(in)
	if r.Verdict != admission.Refused || r.NeededBytes != 20*GiB {
		t.Fatalf("needed = weights + KV at the minimum context: %+v", r)
	}
}

func TestShorterContextLoadsAndSaysSo(t *testing.T) {
	in := base()
	in.ModelBytes = 10 * GiB
	in.KVMinBytes = 1 * GiB
	in.KVFullBytes = 16 * GiB // 26 > 19: only a shorter context fits
	r := admission.Check(in)
	if r.Verdict != admission.ShorterContext {
		t.Fatalf("want shorter_context: %+v", r)
	}
	if r.Refused() {
		t.Error("a shorter context is not a refusal")
	}
}

func TestStrictCountsGPUMemoryOnly(t *testing.T) {
	in := base()
	in.Setting = admission.Strict
	in.ModelBytes = 12 * GiB // 11 GiB on the GPU; system memory not counted
	if r := admission.Check(in); r.Verdict != admission.Refused {
		t.Fatalf("Strict must not count system memory: %+v", r)
	}
	in.Offload = false
	in.GPUs = nil
	in.ModelBytes = 1 * GiB
	r := admission.Check(in)
	if r.Verdict != admission.Refused || !strings.Contains(r.Reason, "GPU") {
		t.Fatalf("Strict on a computer the engine runs on the CPU only refuses, and says why: %+v", r)
	}
}

func TestCPUOnlyEngineIgnoresGPUs(t *testing.T) {
	in := base()
	in.Offload = false // -ngl 0: nothing goes on the GPU
	in.GPUs = []admission.GPU{{Name: "iGPU", FreeMiB: -1}}
	in.ModelBytes = 7 * GiB
	r := admission.Check(in)
	if r.Verdict != admission.Fits || r.AvailableBytes != 8*GiB {
		t.Fatalf("CPU only: system allowance only, an unreadable GPU doesn't matter: %+v", r)
	}
}

func TestUnifiedMemoryIsCountedOnceAsSystemMemory(t *testing.T) {
	in := base()
	in.GPUs = []admission.GPU{{Name: "Apple M3", FreeMiB: -1, Unified: true}}
	in.ModelBytes = 7 * GiB
	for _, s := range []string{admission.Balanced, admission.Strict} {
		in.Setting = s
		r := admission.Check(in)
		if r.Verdict != admission.Fits || r.AvailableBytes != 8*GiB {
			t.Fatalf("%s: unified memory is the system allowance, counted once: %+v", s, r)
		}
	}
}

func TestFailOpenWhenFiguresAreMissing(t *testing.T) {
	cases := map[string]func(*admission.Input){
		"GPU free unknown":    func(in *admission.Input) { in.GPUs[0].FreeMiB = -1 },
		"system free unknown": func(in *admission.Input) { in.SystemFreeBytes = 0 },
		"model size unknown":  func(in *admission.Input) { in.ModelBytes = 0 },
	}
	for name, change := range cases {
		in := base()
		in.ModelBytes = 100 * GiB // would be refused if measured
		change(&in)
		r := admission.Check(in)
		if r.Verdict != admission.NotChecked || r.Reason == "" {
			t.Errorf("%s: want not_checked with a reason, got %+v", name, r)
		}
	}
}

func TestOffNeverRefuses(t *testing.T) {
	in := base()
	in.Setting = admission.Off
	in.ModelBytes = 1000 * GiB
	if r := admission.Check(in); r.Verdict != admission.NotChecked {
		t.Fatalf("Off: %+v", r)
	}
}

func TestTheLoadedModelsMemoryCountsWhenItIsSwappedOut(t *testing.T) {
	in := base()
	in.ModelBytes = 20 * GiB
	in.ReleasingBytes = 2 * GiB // the model being replaced
	if r := admission.Check(in); r.Verdict != admission.Fits {
		t.Fatalf("memory freed by the swap counts: %+v", r)
	}
}

func TestStricterWinsAndUnknownMeansBalanced(t *testing.T) {
	if admission.Stricter(admission.Off, admission.Strict) != admission.Strict ||
		admission.Stricter(admission.Balanced, admission.Off) != admission.Balanced ||
		admission.Stricter("", admission.Off) != admission.Off {
		t.Error("Stricter wrong")
	}
	if admission.Known("nonsense") != "" || admission.Known("strict") != admission.Strict {
		t.Error("Known wrong")
	}
	if admission.Looser(admission.Off, admission.Balanced) != true || admission.Looser(admission.Strict, admission.Balanced) {
		t.Error("Looser wrong")
	}
}

func TestRefusalCarriesTheFigures(t *testing.T) {
	in := base()
	in.ModelBytes = 30 * GiB
	r := admission.Check(in)
	err := r.Err()
	var ref *admission.RefusedError
	if !errors.As(err, &ref) || ref.Result.NeededBytes != 30*GiB {
		t.Fatalf("Err must be a *RefusedError with the figures: %v", err)
	}
	for _, want := range []string{"30.0 GiB", "19.0 GiB"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("message %q should name %s", err.Error(), want)
		}
	}
	if (admission.Result{Verdict: admission.Fits}).Err() != nil {
		t.Error("a model that fits has no error")
	}
}
