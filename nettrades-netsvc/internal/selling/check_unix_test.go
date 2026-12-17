//go:build !windows

package selling

import (
	"context"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

// Check reports the computer as not dedicated until the Coordinator can mark
// it, so even a computer that passes every other rule can't be sold yet.
func TestCheckAlwaysReportsNotDedicatedForNow(t *testing.T) {
	env, _ := testEnv(t)
	gpus := gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", Name: "NVIDIA H100", Driver: "570.172.08"}}}
	d := Check(context.Background(), env, gpus)
	if d.CanSell {
		t.Fatalf("CanSell must be false while there is no dedicated marking: %+v", d)
	}
	found := false
	for _, r := range d.Reasons {
		if r.Code == ReasonNotDedicated {
			found = true
		}
	}
	if !found {
		t.Fatalf("not_dedicated must be among the reasons: %+v", d.Reasons)
	}
}
