package main

import (
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

func TestACardThatIsntUsedIsSaid(t *testing.T) {
	rtx := gpu.Info{Vendor: "nvidia", Name: "RTX 5070 Ti", VRAMTotalMiB: 16303}
	inside := gpu.Info{Vendor: "intel", Name: "UHD", Unified: true}
	apple := gpu.Info{Vendor: "apple", Name: "Apple M4", Unified: true}
	for name, c := range map[string]struct {
		cards  []gpu.Info
		usable []string
		wanted bool
		goos   string
		arch   string
		wsl    bool
		says   string // "": nothing
	}{
		"in WSL":                     {[]gpu.Info{rtx}, nil, true, "linux", "amd64", true, "in Windows itself"},
		"on Linux":                   {[]gpu.Info{rtx}, nil, true, "linux", "amd64", false, "Vulkan"},
		"on Windows":                 {[]gpu.Info{inside, rtx}, nil, true, "windows", "amd64", false, "RTX 5070 Ti can't be used. Install the newest driver"},
		"on a Mac":                   {[]gpu.Info{apple}, nil, true, "darwin", "arm64", false, "Apple M4"},
		"it is used":                 {[]gpu.Info{rtx}, []string{"RTX 5070 Ti"}, true, "windows", "amd64", false, ""},
		"no card":                    {nil, nil, true, "linux", "amd64", false, ""},
		"only one in the processor":  {[]gpu.Info{inside}, nil, true, "windows", "amd64", false, ""},
		"the processor was wanted":   {[]gpu.Info{rtx}, nil, false, "windows", "amd64", false, ""},
		"an engine without the part": {[]gpu.Info{rtx}, nil, true, "linux", "arm64", false, ""},
	} {
		got := cardNotUsed(c.cards, c.usable, c.wanted, c.goos, c.arch, c.wsl)
		if (got == "") != (c.says == "") || !strings.Contains(got, c.says) {
			t.Errorf("%s: %q", name, got)
		}
	}
}
