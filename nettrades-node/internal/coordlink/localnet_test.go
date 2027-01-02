package coordlink

import (
	"errors"
	"net"
	"os"
	"strings"
	"syscall"
	"testing"
)

func TestAMacSaysWhereThePermissionIs(t *testing.T) {
	away := &net.OpError{Op: "dial", Net: "tcp", Err: os.NewSyscallError("connect", syscall.EHOSTUNREACH)}
	refused := &net.OpError{Op: "dial", Net: "tcp", Err: os.NewSyscallError("connect", syscall.ECONNREFUSED)}
	for _, c := range []struct {
		goos, address string
		err           error
		says          bool
	}{
		{"darwin", "192.168.1.10:8443", away, true},
		{"darwin", "[fd00::10]:8443", away, true},
		{"darwin", "coordinator.local:8443", away, true},
		{"darwin", "203.0.113.7:8443", away, false}, // not in the same network
		{"darwin", "192.168.1.10:8443", refused, false},
		{"linux", "192.168.1.10:8443", away, false},
		{"darwin", "192.168.1.10:8443", nil, false},
	} {
		err := explain(c.goos, c.address, c.err)
		if !errors.Is(err, c.err) {
			t.Errorf("%v: the reason is lost: %v", c, err)
		}
		if says := err != nil && strings.Contains(err.Error(), "Privacy & Security, Local Network"); says != c.says {
			t.Errorf("%v: %v", c, err)
		}
	}
}
