package presence

import (
	"encoding/binary"
	"os"
	"testing"
)

func TestTheStateOfASession(t *testing.T) {
	info := func(level, flags uint32, user string) []byte {
		b := make([]byte, 200)
		binary.LittleEndian.PutUint32(b, level)
		binary.LittleEndian.PutUint32(b[16:], flags)
		for i, c := range []byte(user) {
			b[86+2*i] = c
		}
		return b
	}
	for name, c := range map[string]struct {
		info     []byte
		somebody bool
		fails    bool
	}{
		"somebody works":       {info(1, 1, "p"), true, false},
		"locked":               {info(1, 0, "p"), false, false},
		"not known":            {info(1, 0xFFFFFFFF, "p"), true, false},
		"nobody is signed in":  {info(1, 1, ""), false, false},
		"another kind of info": {info(2, 0, "p"), true, true},
		"too short":            {make([]byte, 40), true, true},
	} {
		got, err := atTheScreen(c.info)
		if got != c.somebody || (err != nil) != c.fails {
			t.Errorf("%s: somebody=%v err=%v", name, got, err)
		}
	}
}

// A program sees only the keyboard of its own session.
func TestWhetherAProgramRunsAtTheScreen(t *testing.T) {
	for _, none := range []int{-1, 0, 1 << 40} {
		if AtTheScreen(none) {
			t.Errorf("program %d runs at the screen", none)
		}
	}
	t.Logf("this test: %v, kept on: %v", AtTheScreen(os.Getpid()), keptOn())
}
