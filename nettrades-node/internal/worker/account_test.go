//go:build !windows

package worker

import (
	"os"
	"os/exec"
	"testing"
)

func TestAccountIsOnlySwitchedWhenRoot(t *testing.T) {
	prep, err := AccountFor("nettrades-rpc-does-not-exist")
	if os.Geteuid() != 0 {
		if err != nil || prep != nil {
			t.Fatalf("not root: nothing to switch, got %v %v", prep != nil, err)
		}
		return
	}
	// As root, a missing account is refused: rpc-server never runs as root.
	if err == nil {
		t.Fatal("as root, a missing account must be an error")
	}
	prep, err = AccountFor("nobody")
	if err != nil || prep == nil {
		t.Fatalf("as root with an account: %v", err)
	}
	cmd := exec.Command("true")
	prep(cmd)
	if cmd.SysProcAttr == nil || cmd.SysProcAttr.Credential == nil || cmd.SysProcAttr.Credential.Uid == 0 {
		t.Fatal("the child must run as the account, never as root")
	}
}
