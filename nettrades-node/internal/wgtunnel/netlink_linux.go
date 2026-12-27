// =============================================================================
// FILE: nettrades-node/internal/wgtunnel/netlink_linux.go
// PURPOSE:
//   The four things a tunnel needs from the Linux kernel besides WireGuard's
//   own settings: make and remove the network interface, give it its
//   addresses, and route the Coordinator's network through it. The program
//   asks the kernel itself (rtnetlink), so no other program must be installed.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package wgtunnel

import (
	"encoding/binary"
	"errors"
	"fmt"
	"net"
	"net/netip"

	"github.com/mdlayher/netlink"
	"golang.org/x/sys/unix"
)

type routes struct{ c *netlink.Conn }

func openRoutes() (routes, error) {
	c, err := netlink.Dial(unix.NETLINK_ROUTE, nil)
	return routes{c}, err
}

func (r routes) Close() { _ = r.c.Close() }

func (r routes) ask(kind uint16, flags netlink.HeaderFlags, head []byte, attributes func(*netlink.AttributeEncoder)) error {
	e := netlink.NewAttributeEncoder()
	if attributes != nil {
		attributes(e)
	}
	body, err := e.Encode()
	if err != nil {
		return err
	}
	_, err = r.c.Execute(netlink.Message{
		Header: netlink.Header{Type: netlink.HeaderType(kind), Flags: netlink.Request | netlink.Acknowledge | flags},
		Data:   append(head, body...),
	})
	return err
}

// link is the kernel's struct ifinfomsg.
func link(index int, flags uint32) []byte {
	b := make([]byte, unix.SizeofIfInfomsg)
	binary.NativeEndian.PutUint32(b[4:], uint32(index))
	binary.NativeEndian.PutUint32(b[8:], flags)
	binary.NativeEndian.PutUint32(b[12:], flags) // which flags to change
	return b
}

// create makes the interface and returns its number.
func (r routes) create(name string) (int, error) {
	err := r.ask(unix.RTM_NEWLINK, netlink.Create|netlink.Excl, link(0, 0), func(e *netlink.AttributeEncoder) {
		e.String(unix.IFLA_IFNAME, name)
		e.Nested(unix.IFLA_LINKINFO, func(e *netlink.AttributeEncoder) error {
			e.String(unix.IFLA_INFO_KIND, "wireguard")
			return nil
		})
	})
	switch {
	case errors.Is(err, unix.EOPNOTSUPP):
		return 0, errors.New("the kernel of this computer has no WireGuard (Linux has it since version 5.6). Nothing is connected without it")
	case errors.Is(err, unix.EPERM):
		return 0, errors.New("making a network interface needs administrator rights")
	case err != nil:
		return 0, fmt.Errorf("the interface %s can't be made: %w", name, err)
	}
	i, err := net.InterfaceByName(name)
	if err != nil {
		return 0, err
	}
	return i.Index, nil
}

func (r routes) remove(index int) error {
	return r.ask(unix.RTM_DELLINK, 0, link(index, 0), nil)
}

func (r routes) up(index, mtu int) error {
	return r.ask(unix.RTM_NEWLINK, 0, link(index, unix.IFF_UP), func(e *netlink.AttributeEncoder) {
		e.Uint32(unix.IFLA_MTU, uint32(mtu))
	})
}

func family(a netip.Addr) byte {
	if a.Is4() {
		return unix.AF_INET
	}
	return unix.AF_INET6
}

// address gives the interface one address, for itself alone: which network is
// behind the tunnel is for route() to say.
func (r routes) address(index int, a netip.Addr) error {
	b := make([]byte, unix.SizeofIfAddrmsg)
	b[0], b[1] = family(a), byte(a.BitLen())
	binary.NativeEndian.PutUint32(b[4:], uint32(index))
	return r.ask(unix.RTM_NEWADDR, netlink.Create|netlink.Excl, b, func(e *netlink.AttributeEncoder) {
		e.Bytes(unix.IFA_LOCAL, a.AsSlice())
		e.Bytes(unix.IFA_ADDRESS, a.AsSlice())
	})
}

// route sends a network through the interface. It never replaces a route that
// is there: the network could be the one the computer is in.
func (r routes) route(index int, p netip.Prefix) error {
	b := make([]byte, unix.SizeofRtMsg)
	b[0], b[1] = family(p.Addr()), byte(p.Bits())
	b[4], b[5], b[7] = unix.RT_TABLE_MAIN, unix.RTPROT_STATIC, unix.RTN_UNICAST
	if p.Addr().Is4() {
		b[6] = unix.RT_SCOPE_LINK
	}
	err := r.ask(unix.RTM_NEWROUTE, netlink.Create|netlink.Excl, b, func(e *netlink.AttributeEncoder) {
		e.Bytes(unix.RTA_DST, p.Addr().AsSlice())
		e.Uint32(unix.RTA_OIF, uint32(index))
	})
	if errors.Is(err, unix.EEXIST) {
		return fmt.Errorf("this computer already has a way to the network %s, so the tunnel can't have it too. If it is the network this computer is in, the Coordinator's private network needs other addresses", p)
	}
	return err
}
