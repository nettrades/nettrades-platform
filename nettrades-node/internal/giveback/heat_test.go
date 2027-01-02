package giveback

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// warmWorld has a card whose temperature the test sets, and a limit of 80 °C.
func warmWorld() (x *world, degrees *float64, reads *int) {
	x, degrees, reads = newWorld(0), new(float64), new(int)
	x.w.Heat = func(context.Context) gpu.Result {
		*reads++
		return gpu.Result{GPUs: []gpu.Info{{Vendor: "intel", TempC: -1}, {Vendor: "nvidia", TempC: *degrees}}}
	}
	x.w.Limit = func() int { return 80 }
	return x, degrees, reads
}

func refusal(t *testing.T, w *Watch) *TooHotError {
	t.Helper()
	_, done, err := w.Begin(context.Background())
	if err == nil {
		done()
		return nil
	}
	hot, ok := errors.AsType[*TooHotError](err)
	if !ok {
		t.Fatalf("another error: %v", err)
	}
	return hot
}

func TestACardThatIsTooHotGetsNoNewQuestions(t *testing.T) {
	x, degrees, _ := warmWorld()
	for _, step := range []struct {
		degrees float64
		hot     bool
		why     string
	}{
		{80, false, "the limit itself is allowed"},
		{90, false, "one reading may be a peak"},
		{80, false, "it was one"},
		{81, false, "the first of two"},
		{82, true, "the second"},
		{71, true, "cooler, but not by 10 degrees"},
		{70, false, "cool enough"},
		{79, false, "warm, but it is under the limit"},
	} {
		*degrees = step.degrees
		x.look()
		if got := refusal(t, x.w); (got != nil) != step.hot {
			t.Fatalf("%v °C (%s): refused %v", step.degrees, step.why, got)
		}
		if h := x.w.TooHot(); step.hot && (h == nil || *h != Heat{int(step.degrees), 80}) {
			t.Errorf("%v °C: it says %+v", step.degrees, h)
		}
	}
	if x.stops != 0 {
		t.Error("a model that had nothing to do was stopped")
	}
}

func TestAnAnswerMayEndWhenTheCardIsTooHot(t *testing.T) {
	x, degrees, _ := warmWorld()
	_, done := x.request(t)
	defer done()
	*degrees = 90
	x.look()
	x.look()
	x.now = x.now.Add(FinishHot - time.Second)
	x.look()
	if x.stops != 0 {
		t.Fatal("stopped too soon")
	}
	x.now = x.now.Add(time.Second)
	x.look()
	if x.stops != 1 || x.w.Why() != Hot {
		t.Fatalf("stops %d, why %q", x.stops, x.w.Why())
	}
	if refusal(t, x.w) == nil {
		t.Error("the model would be loaded again at once")
	}
	*degrees = 60 // it is seen although no model is loaded
	x.look()
	if model, done := x.request(t); model != "m.gguf" {
		t.Errorf("the next one learns of %q", model)
	} else {
		done()
	}
}

// Else the computer would never answer again.
func TestACardThatStopsTellingItsHeatIsntHotForEver(t *testing.T) {
	x, degrees, _ := warmWorld()
	*degrees = 90
	x.look()
	x.look()
	*degrees = -1
	x.look()
	if refusal(t, x.w) == nil {
		t.Fatal("one reading that failed is enough")
	}
	x.look()
	if got := refusal(t, x.w); got != nil {
		t.Errorf("still refused: %v", got)
	}
}

// Asking a card for its temperature wakes it up.
func TestTheCardIsLeftAloneWithoutAModel(t *testing.T) {
	x, _, reads := warmWorld()
	x.model = ""
	x.look()
	if *reads != 0 {
		t.Errorf("read %d times", *reads)
	}
}
