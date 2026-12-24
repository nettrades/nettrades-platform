package sandbox

import "testing"

// /health reports one level for each kind of kernel (issue #190).
func TestLevelForEachKernel(t *testing.T) {
	cases := []struct {
		abi     int
		enabled bool
		want    Level
	}{
		{0, true, LevelUnavailable}, // before 5.13, or Landlock off
		{1, true, LevelPartial},     // 5.13
		{3, true, LevelPartial},     // Ubuntu 22.04's 5.15 has ABI 1; 6.2 to 6.6 have 2 and 3
		{4, true, LevelFull},        // 6.7: network rules
		{7, true, LevelFull},
		{7, false, LevelOff},
		{0, false, LevelOff},
	}
	for _, c := range cases {
		if got := LevelFor(c.abi, c.enabled); got != c.want {
			t.Errorf("LevelFor(%d, %v) = %q, want %q", c.abi, c.enabled, got, c.want)
		}
	}
}
