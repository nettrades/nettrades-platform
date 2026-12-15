package main

import (
	"strings"
	"testing"
)

func TestNodeDirSDDL(t *testing.T) {
	s, err := nodeDirSDDL("")
	if err != nil || s != "O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)" {
		t.Fatalf("%q %v", s, err)
	}
	s, err = nodeDirSDDL("S-1-5-21-1004336348-1177238915-682003330-1001")
	if err != nil || !strings.HasSuffix(s, "(A;OICI;FR;;;S-1-5-21-1004336348-1177238915-682003330-1001)") {
		t.Fatalf("%q %v", s, err)
	}
	if daclTooOpen(s) {
		t.Error("node dir DACL must not be too open")
	}
	for _, bad := range []string{"BU", "S-1-5-21)(A;;FA;;;WD", "s-1-5-32-545", "S-1"} {
		if _, err := nodeDirSDDL(bad); err == nil {
			t.Errorf("%q must be refused (SDDL injection)", bad)
		}
	}
}

func TestDaclTooOpen(t *testing.T) {
	if !daclTooOpen("O:BAD:(A;OICI;FA;;;SY)(A;OICIID;0x1200a9;;;BU)") {
		t.Error("inherited Users ACE must be detected")
	}
	if !daclTooOpen("D:(A;;FA;;;WD)") {
		t.Error("Everyone must be detected")
	}
	if daclTooOpen("O:BUD:P(A;;FA;;;SY)") {
		t.Error("owner field is not a DACL entry")
	}
	if !daclTooOpen(parentDirSDDL) {
		t.Error("parentDirSDDL deliberately lets Users traverse; it must never be used for the token directory")
	}
}
