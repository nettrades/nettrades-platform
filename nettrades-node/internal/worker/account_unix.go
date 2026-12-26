//go:build !windows

package worker

import (
	"fmt"
	"os"
	"os/exec"
	"os/user"
	"strconv"
	"syscall"
)

// gpuGroups give the account access to the GPU device files. A group that
// doesn't exist is skipped: the distribution doesn't use it.
var gpuGroups = []string{"video", "render"}

// AccountFor returns a function that makes a command run as name, when the
// daemon runs as root. When it doesn't, the child already runs as the
// daemon's own unprivileged account, and AccountFor returns nil. As root, a
// missing account is an error: rpc-server is then not started rather than
// started as root.
func AccountFor(name string) (func(*exec.Cmd), error) {
	if os.Geteuid() != 0 {
		return nil, nil
	}
	u, err := user.Lookup(name)
	if err != nil {
		return nil, fmt.Errorf("worker: rpc-server account %q doesn't exist; run the installer to create it (rpc-server never runs as root)", name)
	}
	uid, err1 := strconv.ParseUint(u.Uid, 10, 32)
	gid, err2 := strconv.ParseUint(u.Gid, 10, 32)
	if err1 != nil || err2 != nil || uid == 0 {
		return nil, fmt.Errorf("worker: rpc-server account %q can't be used", name)
	}
	var groups []uint32
	for _, g := range gpuGroups {
		if grp, err := user.LookupGroup(g); err == nil {
			if id, err := strconv.ParseUint(grp.Gid, 10, 32); err == nil {
				groups = append(groups, uint32(id))
			}
		}
	}
	cred := &syscall.Credential{Uid: uint32(uid), Gid: uint32(gid), Groups: groups}
	return func(cmd *exec.Cmd) {
		if cmd.SysProcAttr == nil {
			cmd.SysProcAttr = &syscall.SysProcAttr{}
		}
		cmd.SysProcAttr.Credential = cred
	}, nil
}
