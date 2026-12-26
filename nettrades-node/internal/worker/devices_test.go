package worker

import (
	"reflect"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

func TestTheCardsRPCServerNames(t *testing.T) {
	for name, c := range map[string]struct {
		text string
		want []Device
	}{
		"the ready-made one": {
			"  Vulkan0: AMD Radeon RX 6700 XT (RADV NAVI22) (12272 MiB, 12100 MiB free)\n  CPU: AMD Ryzen 7 (64000 MiB, 64000 MiB free)\n",
			[]Device{{"Vulkan0", "AMD Radeon RX 6700 XT (RADV NAVI22)", 12272}},
		},
		"compiled for CUDA, with Vulkan": {
			"  CUDA0: NVIDIA GeForce RTX 4090 (24564 MiB, 24000 MiB free)\n" +
				"  Vulkan0: NVIDIA GeForce RTX 4090 (24564 MiB, 24000 MiB free)\n" +
				"  Vulkan1: AMD Radeon RX 7900 XTX (24560 MiB, 24000 MiB free)\n",
			[]Device{{"CUDA0", "NVIDIA GeForce RTX 4090", 24564}, {"Vulkan1", "AMD Radeon RX 7900 XTX", 24560}},
		},
		"no graphics card": {"  BLAS: OpenBLAS (0 MiB, 0 MiB free)\n  CPU: x (1 MiB, 1 MiB free)\n", nil},
	} {
		if got := parseDevices(c.text); !reflect.DeepEqual(got, c.want) {
			t.Errorf("%s: %+v, want %+v", name, got, c.want)
		}
	}
}

// A computer whose card rpc-server can't use must not work on its processor
// without a word.
func TestACardThatCannotBeUsedIsAnError(t *testing.T) {
	card := []gpu.Info{{Vendor: "nvidia", Name: "NVIDIA GeForce RTX 4090"}}
	err := checkFound(nil, card)
	if err == nil || !strings.Contains(err.Error(), "RTX 4090") || !strings.Contains(err.Error(), "--build") {
		t.Fatalf("the error must name the card and the way out: %v", err)
	}
	if err := checkFound([]Device{{ID: "Vulkan0"}}, card); err != nil {
		t.Fatal(err)
	}
	// The graphics of an Intel processor are no loss.
	if err := checkFound(nil, []gpu.Info{{Vendor: "intel", Unified: true}}); err != nil {
		t.Fatal(err)
	}
}
