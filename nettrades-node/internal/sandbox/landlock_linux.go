// =============================================================================
// FILE: nettrades-node/internal/sandbox/landlock_linux.go
// PURPOSE:
//   The Linux half of the engine sandbox (issue #190): Landlock.
//
//   Landlock is a stackable Linux security module that an unprivileged
//   process can use to restrict itself and everything it then runs. The
//   rights a ruleset "handles" are refused unless a rule allows them for a
//   path (beneath a folder, or one file) or a TCP port. Rights the kernel
//   does not know are left out of the ruleset, so one binary works on every
//   kernel from 5.13 (ABI 1) on:
//     ABI 1  files: execute, read, write, list, create, remove, ...
//     ABI 2  + REFER (link or rename into another folder)
//     ABI 3  + TRUNCATE
//     ABI 4  + TCP bind and connect
//     ABI 5  IOCTL_DEV: never handled, the GPU drivers need their ioctls
//     ABI 6  + scopes: no signals to, and no abstract Unix sockets of,
//            processes outside the sandbox
//   Newer rights (UDP, resolving pathname Unix sockets) are added when the
//   kernel accepts them: a ruleset is first created with them as a probe.
//
//   Landlock restricts the calling thread, and what that thread runs next.
//   Apply therefore locks the goroutine to its OS thread; the caller
//   (Exec) replaces the process image from that same thread.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

//go:build linux

package sandbox

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"syscall"
	"unsafe"

	"golang.org/x/sys/unix"
)

// File-system rights, by the ABI that introduced them.
const (
	fsABI1 = unix.LANDLOCK_ACCESS_FS_EXECUTE | unix.LANDLOCK_ACCESS_FS_WRITE_FILE |
		unix.LANDLOCK_ACCESS_FS_READ_FILE | unix.LANDLOCK_ACCESS_FS_READ_DIR |
		unix.LANDLOCK_ACCESS_FS_REMOVE_DIR | unix.LANDLOCK_ACCESS_FS_REMOVE_FILE |
		unix.LANDLOCK_ACCESS_FS_MAKE_CHAR | unix.LANDLOCK_ACCESS_FS_MAKE_DIR |
		unix.LANDLOCK_ACCESS_FS_MAKE_REG | unix.LANDLOCK_ACCESS_FS_MAKE_SOCK |
		unix.LANDLOCK_ACCESS_FS_MAKE_FIFO | unix.LANDLOCK_ACCESS_FS_MAKE_BLOCK |
		unix.LANDLOCK_ACCESS_FS_MAKE_SYM
	fsABI2 = unix.LANDLOCK_ACCESS_FS_REFER
	fsABI3 = unix.LANDLOCK_ACCESS_FS_TRUNCATE
	// Connecting to a pathname Unix socket (a newer right, probed).
	fsResolveUnix = unix.LANDLOCK_ACCESS_FS_RESOLVE_UNIX

	netTCP = unix.LANDLOCK_ACCESS_NET_BIND_TCP | unix.LANDLOCK_ACCESS_NET_CONNECT_TCP
	// UDP (a newer right, probed): the engine needs none.
	netUDP = unix.LANDLOCK_ACCESS_NET_BIND_UDP | unix.LANDLOCK_ACCESS_NET_CONNECT_SEND_UDP

	scopeABI6 = unix.LANDLOCK_SCOPE_ABSTRACT_UNIX_SOCKET | unix.LANDLOCK_SCOPE_SIGNAL

	// The rights a rule on a single file may carry; the others apply only
	// to folders, and the kernel refuses them on a file.
	fileRights = unix.LANDLOCK_ACCESS_FS_EXECUTE | unix.LANDLOCK_ACCESS_FS_WRITE_FILE |
		unix.LANDLOCK_ACCESS_FS_READ_FILE | unix.LANDLOCK_ACCESS_FS_TRUNCATE

	readRights  = unix.LANDLOCK_ACCESS_FS_READ_FILE | unix.LANDLOCK_ACCESS_FS_READ_DIR
	writeRights = readRights | unix.LANDLOCK_ACCESS_FS_WRITE_FILE |
		unix.LANDLOCK_ACCESS_FS_TRUNCATE | unix.LANDLOCK_ACCESS_FS_MAKE_REG |
		unix.LANDLOCK_ACCESS_FS_MAKE_DIR | unix.LANDLOCK_ACCESS_FS_REMOVE_FILE |
		unix.LANDLOCK_ACCESS_FS_REMOVE_DIR
	execRights = unix.LANDLOCK_ACCESS_FS_EXECUTE | unix.LANDLOCK_ACCESS_FS_READ_FILE

	ruleNetPort = 2 // LANDLOCK_RULE_NET_PORT
)

// The kernel's structures. rulesetAttr grows with the ABI; its size is
// passed, so an older kernel reads only the fields it knows.
type rulesetAttr struct {
	fs, net, scoped uint64
}

type pathBeneathAttr struct { // packed in the kernel: 12 bytes are read
	allowed  uint64
	parentFd int32
	_        int32
}

type netPortAttr struct {
	allowed uint64
	port    uint64
}

// ABI returns the kernel's Landlock ABI version, or 0 when Landlock is
// missing or switched off.
func ABI() int {
	v, _, errno := unix.Syscall(unix.SYS_LANDLOCK_CREATE_RULESET, 0, 0, unix.LANDLOCK_CREATE_RULESET_VERSION)
	if errno != 0 {
		return 0
	}
	return int(v)
}

// Detect is the level this computer gives the engine. "full" needs both
// Landlock's network rules (ABI 4) and the socket filter, which keeps every
// Internet socket the engine opens within those rules.
func Detect(enabled bool) Level {
	l := LevelFor(ABI(), enabled)
	if l == LevelFull && !socketFilterSupported() {
		l = LevelPartial
	}
	return l
}

func createRuleset(attr rulesetAttr, size uintptr) (int, error) {
	fd, _, errno := unix.Syscall(unix.SYS_LANDLOCK_CREATE_RULESET,
		uintptr(unsafe.Pointer(&attr)), size, 0)
	if errno != 0 {
		return -1, errno
	}
	return int(fd), nil
}

// handled works out the rights to handle on this kernel.
func handled(abi int) (rulesetAttr, uintptr) {
	var a rulesetAttr
	size := unsafe.Sizeof(uint64(0)) // ABI 1-3: handled_access_fs only
	a.fs = fsABI1
	if abi >= 2 {
		a.fs |= fsABI2
	}
	if abi >= 3 {
		a.fs |= fsABI3
	}
	if abi >= 4 {
		a.net = netTCP
		size = 2 * unsafe.Sizeof(uint64(0))
	}
	if abi >= 6 {
		a.scoped = scopeABI6
		size = unsafe.Sizeof(a)
	}
	// Newer rights: kept only if the kernel accepts a ruleset with them.
	probe := func(t rulesetAttr) bool {
		fd, err := createRuleset(t, size)
		if err != nil {
			return false
		}
		unix.Close(fd)
		return true
	}
	if t := a; abi >= 4 {
		t.net |= netUDP
		if probe(t) {
			a = t
		}
	}
	if t := a; abi >= 1 {
		t.fs |= fsResolveUnix
		if probe(t) {
			a = t
		}
	}
	return a, size
}

// addPath allows rights beneath path (a folder) or on path (a file). A path
// that doesn't exist is skipped: not every computer has every GPU driver.
func addPath(ruleset int, path string, rights, handledFS uint64) error {
	fd, err := unix.Open(path, unix.O_PATH|unix.O_CLOEXEC, 0)
	if err != nil {
		if errors.Is(err, unix.ENOENT) || errors.Is(err, unix.ENOTDIR) {
			return nil
		}
		return fmt.Errorf("open %s: %w", path, err)
	}
	defer unix.Close(fd)
	var st unix.Stat_t
	if err := unix.Fstat(fd, &st); err != nil {
		return fmt.Errorf("stat %s: %w", path, err)
	}
	if st.Mode&unix.S_IFMT != unix.S_IFDIR {
		rights &= fileRights
	}
	rights &= handledFS
	if rights == 0 {
		return nil
	}
	attr := pathBeneathAttr{allowed: rights, parentFd: int32(fd)}
	_, _, errno := unix.Syscall6(unix.SYS_LANDLOCK_ADD_RULE, uintptr(ruleset),
		unix.LANDLOCK_RULE_PATH_BENEATH, uintptr(unsafe.Pointer(&attr)), 0, 0, 0)
	if errno != 0 {
		return fmt.Errorf("allow %s: %w", path, errno)
	}
	return nil
}

func addPort(ruleset int, port int) error {
	attr := netPortAttr{allowed: unix.LANDLOCK_ACCESS_NET_BIND_TCP, port: uint64(port)}
	_, _, errno := unix.Syscall6(unix.SYS_LANDLOCK_ADD_RULE, uintptr(ruleset),
		ruleNetPort, uintptr(unsafe.Pointer(&attr)), 0, 0, 0)
	if errno != 0 {
		return fmt.Errorf("allow port %d: %w", port, errno)
	}
	return nil
}

// expand resolves the shell-style patterns in a list (/dev/nvidia*).
func expand(paths []string) []string {
	var out []string
	for _, p := range paths {
		if m, err := filepath.Glob(p); err == nil && len(m) > 0 {
			out = append(out, m...)
		} else {
			out = append(out, p)
		}
	}
	return out
}

// Apply restricts the calling OS thread, and everything it runs, to p. The
// goroutine stays locked to that thread: the caller must exec from it.
// abi is the kernel's version (ABI()); it must be at least 1.
func Apply(p Policy, abi int) error {
	if abi < 1 {
		return errors.New("landlock is not available on this kernel")
	}
	runtime.LockOSThread()
	attr, size := handled(abi)
	ruleset, err := createRuleset(attr, size)
	if err != nil {
		return fmt.Errorf("landlock_create_ruleset: %w", err)
	}
	defer unix.Close(ruleset)
	for _, r := range expand(p.Read) {
		if err := addPath(ruleset, r, readRights, attr.fs); err != nil {
			return err
		}
	}
	for _, w := range expand(p.Write) {
		if err := addPath(ruleset, w, writeRights, attr.fs); err != nil {
			return err
		}
	}
	for _, x := range expand(p.Exec) {
		if err := addPath(ruleset, x, execRights, attr.fs); err != nil {
			return err
		}
	}
	if attr.net != 0 && p.BindPort > 0 {
		if err := addPort(ruleset, p.BindPort); err != nil {
			return err
		}
	}
	// no_new_privs is required for an unprivileged restrict_self, and it
	// also keeps a set-user-ID program from gaining rights in the sandbox.
	if err := unix.Prctl(unix.PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0); err != nil {
		return fmt.Errorf("no_new_privs: %w", err)
	}
	if _, _, errno := unix.Syscall(unix.SYS_LANDLOCK_RESTRICT_SELF, uintptr(ruleset), 0, 0); errno != 0 {
		return fmt.Errorf("landlock_restrict_self: %w", errno)
	}
	// Internet sockets other than plain TCP are outside Landlock's network
	// rules, so they are refused outright (seccomp_linux.go). Where the
	// filter can't be installed, Detect reports at most "partial".
	if socketFilterSupported() {
		if err := installSocketFilter(); err != nil {
			return err
		}
	}
	return nil
}

// Main is the sandbox-exec subcommand: apply the policy on its command
// line, then become the program after "--". It returns only on failure.
// On a kernel with Landlock, a policy that can't be applied is an error and
// the program is not run; without Landlock the program runs as before.
func Main(args []string) error {
	p, argv, err := ParseArgs(args)
	if err != nil {
		return err
	}
	if abi := ABI(); abi >= 1 {
		if err := Apply(p, abi); err != nil {
			return fmt.Errorf("sandbox-exec: the engine was not started: %w", err)
		}
	}
	return syscall.Exec(argv[0], argv, os.Environ())
}

// Wrap makes cmd start through `self sandbox-exec` under p.
func Wrap(cmd *exec.Cmd, self string, p Policy) { wrap(cmd, self, p) }

// EnginePolicy is what llama-server may touch: its own folder, the models
// folder and its run folder, plus what the system's GPU and CPU support
// read. serverBin, modelsDir and runDir should be absolute.
func EnginePolicy(serverBin, modelsDir, runDir string) Policy {
	return Policy{
		Read: append([]string{
			filepath.Dir(serverBin), modelsDir, runDir,
		}, systemRead...),
		Write: append([]string(nil), systemWrite...),
		Exec:  append([]string{serverBin}, loaders...),
	}
}

// AlonePolicy is for a program that gets what it works on from the NODE and
// needs nothing of this computer but the system's libraries, to start.
func AlonePolicy() Policy {
	return Policy{Read: []string{"/lib", "/lib64", "/usr/lib", "/usr/lib64", "/etc/ld.so.cache"}, Exec: append([]string(nil), loaders...)}
}

// Shared libraries, the loader's cache, GPU driver files (NVIDIA, AMD,
// Intel, Vulkan, OpenCL, WSL), and the parts of /sys and /proc that GPU and
// CPU detection read. /proc/self is this process: it keeps its process ID
// across the exec, so the rule still names the engine.
var systemRead = []string{
	"/lib", "/lib32", "/lib64", "/libx32", "/usr/lib", "/usr/lib32", "/usr/lib64",
	"/usr/local/lib", "/usr/lib/wsl", "/usr/local/cuda*", "/opt/rocm*", "/opt/amdgpu",
	"/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d",
	"/usr/share/vulkan", "/etc/vulkan", "/usr/share/glvnd", "/usr/share/egl",
	"/etc/OpenCL", "/usr/share/drirc.d", "/usr/share/libdrm",
	"/sys/devices", "/sys/bus/pci", "/sys/class/drm", "/sys/module/amdgpu",
	"/proc/self", "/proc/driver/nvidia", "/proc/cpuinfo", "/proc/meminfo", "/proc/stat",
	"/dev/urandom", "/dev/random", "/etc/localtime",
}

// GPU device nodes and shared memory. Device ioctls are not restricted.
var systemWrite = []string{
	"/dev/shm", "/dev/null", "/dev/dri", "/dev/kfd", "/dev/nvidia*", "/dev/dxg",
	// The engine's own threads. NVIDIA's CUDA library names the thread it starts
	// (/proc/self/task/<thread>/comm); if it can't, it reports no GPU, and the
	// engine goes on with the CPU alone.
	"/proc/self/task",
}

// The dynamic loaders: the kernel opens the engine's interpreter for
// execution too.
var loaders = []string{
	"/lib64/ld-linux-x86-64.so.2", "/lib/ld-linux-aarch64.so.1",
}
