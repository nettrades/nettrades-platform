package main

import (
	"errors"
	"net"
	"net/netip"
	"os"
	"testing"
)

const header = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"

func line(addr, state, uid string) string {
	return "   0: " + addr + " 00000000:0000 " + state + " 00000000:00000000 00:00000000 00000000  " + uid + "        0 1234 1\n"
}

func TestOwnerIn(t *testing.T) {
	node := netip.MustParseAddrPort("127.0.0.1:47800") // port BAB8
	for _, c := range []struct {
		name  string
		table string
		own   bool
		none  bool
	}{
		{"mine", line("0100007F:BAB8", "0A", "1000"), true, false},
		{"root's", line("0100007F:BAB8", "0A", "0"), true, false},
		{"another account's", line("0100007F:BAB8", "0A", "1001"), false, false},
		{"another account's, on every address", line("00000000:BAB8", "0A", "1001"), false, false},
		{"another account's, on every IPv6 address", line("00000000000000000000000000000000:BAB8", "0A", "1001"), false, false},
		{"another account's beside mine", line("0100007F:BAB8", "0A", "1000") + line("00000000:BAB8", "0A", "1001"), false, false},
		{"a connection, not a listener", line("0100007F:BAB8", "01", "1000"), false, true},
		{"another port", line("0100007F:BAB9", "0A", "1000"), false, true},
		{"another address", line("0101A8C0:BAB8", "0A", "1001"), false, true},
	} {
		own, err := ownerIn([]string{header + c.table}, node, 1000)
		if own != c.own || errors.Is(err, os.ErrNotExist) != c.none {
			t.Errorf("%s: %v, %v", c.name, own, err)
		}
	}
}

func TestOwnListener(t *testing.T) {
	for _, on := range []string{"127.0.0.1:0", "[::1]:0"} {
		l, err := net.Listen("tcp", on)
		if err != nil {
			t.Logf("%s: %v", on, err) // a computer without IPv6
			continue
		}
		a := netip.MustParseAddrPort(l.Addr().String())
		if own, err := ownListener(a); !own || err != nil {
			t.Errorf("%s: %v, %v", a, own, err)
		}
		l.Close()
		if _, err := ownListener(a); !errors.Is(err, os.ErrNotExist) {
			t.Errorf("%s closed: %v", a, err)
		}
	}
}
