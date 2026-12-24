// =============================================================================
// FILE: nettrades-netsvc/internal/sandbox/seccomp_linux.go
// PURPOSE:
//   The socket filter of the engine sandbox (issue #190).
//
//   Landlock's network rules apply to TCP. The engine needs nothing else: it
//   serves HTTP on its own loopback TCP port. So, next to the Landlock
//   ruleset, a seccomp filter lets it create Internet sockets of one kind
//   only, plain TCP (SOCK_STREAM with protocol 0 or IPPROTO_TCP), the kind
//   Landlock restricts. Every other Internet socket, and io_uring (which can
//   create sockets without the socket() system call), is refused with
//   EACCES. Sockets of other families (Unix, netlink) are not affected.
//
//   System calls of another architecture (32-bit calls on a 64-bit kernel,
//   x32) are refused too: they would reach socket() under other numbers.
//
//   Like Landlock, the filter needs no privileges once no_new_privs is set,
//   applies to the calling thread, and is kept across execve.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

//go:build linux

package sandbox

import (
	"errors"
	"fmt"
	"runtime"
	"unsafe"

	"golang.org/x/sys/unix"
)

// The offsets of struct seccomp_data: nr, arch, instruction_pointer, args[6].
const (
	offNr   = 0
	offArch = 4
	offArg0 = 16 // socket(domain, ...): the low 32 bits on little-endian
	offArg1 = 24 // type
	offArg2 = 32 // protocol

	x32Bit       = 0x40000000 // __X32_SYSCALL_BIT
	sockTypeMask = 0xf        // SOCK_TYPE_MASK: strips SOCK_NONBLOCK and SOCK_CLOEXEC
)

// auditArch is this program's architecture as seccomp names it; 0 when the
// filter isn't built for it.
func auditArch() uint32 {
	switch runtime.GOARCH {
	case "amd64":
		return unix.AUDIT_ARCH_X86_64
	case "arm64":
		return unix.AUDIT_ARCH_AARCH64
	}
	return 0
}

// socketFilterSupported reports whether the filter can be installed here:
// a supported architecture, and a kernel with seccomp.
func socketFilterSupported() bool {
	if auditArch() == 0 {
		return false
	}
	_, err := unix.PrctlRetInt(unix.PR_GET_SECCOMP, 0, 0, 0, 0)
	return err == nil
}

func stmt(code uint16, k uint32) unix.SockFilter { return unix.SockFilter{Code: code, K: k} }

func jump(code uint16, k uint32, jt, jf uint8) unix.SockFilter {
	return unix.SockFilter{Code: code, Jt: jt, Jf: jf, K: k}
}

// socketFilter is the BPF program. Jumps count the instructions skipped.
func socketFilter() []unix.SockFilter {
	const (
		ld    = unix.BPF_LD | unix.BPF_W | unix.BPF_ABS
		jeq   = unix.BPF_JMP | unix.BPF_JEQ | unix.BPF_K
		jge   = unix.BPF_JMP | unix.BPF_JGE | unix.BPF_K
		and   = unix.BPF_ALU | unix.BPF_AND | unix.BPF_K
		ret   = unix.BPF_RET | unix.BPF_K
		allow = unix.SECCOMP_RET_ALLOW
		deny  = unix.SECCOMP_RET_ERRNO | uint32(unix.EACCES)
	)
	return []unix.SockFilter{
		/* 0 */ stmt(ld, offArch),
		/* 1 */ jump(jeq, auditArch(), 1, 0),
		/* 2 */ stmt(ret, deny), // another architecture
		/* 3 */ stmt(ld, offNr),
		/* 4 */ jump(jge, x32Bit, 0, 1),
		/* 5 */ stmt(ret, deny), // x32
		/* 6 */ jump(jeq, uint32(unix.SYS_IO_URING_SETUP), 0, 1),
		/* 7 */ stmt(ret, deny),
		/* 8 */ jump(jeq, uint32(unix.SYS_SOCKET), 1, 0),
		/* 9 */ stmt(ret, allow), // any other system call
		/* 10 */ stmt(ld, offArg0),
		/* 11 */ jump(jeq, unix.AF_INET, 2, 0),
		/* 12 */ jump(jeq, unix.AF_INET6, 1, 0),
		/* 13 */ stmt(ret, allow), // Unix, netlink and other families
		/* 14 */ stmt(ld, offArg1),
		/* 15 */ stmt(and, sockTypeMask),
		/* 16 */ jump(jeq, unix.SOCK_STREAM, 1, 0),
		/* 17 */ stmt(ret, deny), // UDP, raw, SCTP and the rest
		/* 18 */ stmt(ld, offArg2),
		/* 19 */ jump(jeq, 0, 1, 0),
		/* 20 */ jump(jeq, unix.IPPROTO_TCP, 0, 1),
		/* 21 */ stmt(ret, allow), // plain TCP: Landlock's rules apply
		/* 22 */ stmt(ret, deny), // MPTCP, SCTP streams and the rest
	}
}

// installSocketFilter installs the filter on the calling thread. no_new_privs
// must already be set.
func installSocketFilter() error {
	if auditArch() == 0 {
		return errors.New("the socket filter is not built for " + runtime.GOARCH)
	}
	prog := socketFilter()
	fprog := unix.SockFprog{Len: uint16(len(prog)), Filter: &prog[0]}
	if err := unix.Prctl(unix.PR_SET_SECCOMP, unix.SECCOMP_MODE_FILTER,
		uintptr(unsafe.Pointer(&fprog)), 0, 0); err != nil {
		return fmt.Errorf("seccomp: %w", err)
	}
	runtime.KeepAlive(prog)
	return nil
}
