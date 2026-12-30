package awake

import (
	"os"
	"path/filepath"
	"testing"
)

func TestTheBatteryOfTheComputer(t *testing.T) {
	type supply map[string]string
	battery := func(status string) supply { return supply{"type": "Battery", "status": status} }
	mains := func(online string) supply { return supply{"type": "Mains", "online": online} }
	for name, c := range map[string]struct {
		supplies map[string]supply
		want     bool
	}{
		"a desktop":            {nil, false},
		"a laptop, plugged in": {map[string]supply{"BAT0": battery("Charging"), "AC": mains("1")}, false},
		"a laptop, unplugged":  {map[string]supply{"BAT0": battery("Discharging"), "AC": mains("0")}, true},
		"a weak supply":        {map[string]supply{"BAT0": battery("Discharging"), "AC": mains("1")}, false},
		"a full battery":       {map[string]supply{"BAT0": battery("Full")}, false},
		"a mouse":              {map[string]supply{"hid": {"type": "Battery", "status": "Discharging", "scope": "Device"}}, false},
	} {
		root := t.TempDir()
		for dir, files := range c.supplies {
			if err := os.Mkdir(filepath.Join(root, dir), 0o755); err != nil {
				t.Fatal(err)
			}
			for file, text := range files {
				if err := os.WriteFile(filepath.Join(root, dir, file), []byte(text+"\n"), 0o644); err != nil {
					t.Fatal(err)
				}
			}
		}
		if got := onBattery(root); got != c.want {
			t.Errorf("%s: %v", name, got)
		}
	}
}
