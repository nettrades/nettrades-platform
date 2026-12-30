package awake

import "testing"

// The real thing: Windows takes the request and gives it back.
func TestWindowsKeepsTheComputerAwake(t *testing.T) {
	for range 3 {
		release, err := systemHold()
		if err != nil {
			t.Fatal(err)
		}
		release()
	}
	t.Logf("on battery: %v", systemOnBattery())
}
