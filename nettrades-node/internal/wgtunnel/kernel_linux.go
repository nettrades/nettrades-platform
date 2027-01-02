// =============================================================================
// FILE: nettrades-node/internal/wgtunnel/kernel_linux.go
// PURPOSE:
//   The tunnel's interface on Linux: the WireGuard that is in the kernel.
//   netlink_linux.go makes the interface, its addresses and its routes.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package wgtunnel

import (
	"fmt"
	"net"

	"golang.zx2c4.com/wireguard/wgctrl"
	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"
)

type kernel struct {
	interfaceName string
	index         int
	wg            *wgctrl.Client
}

// open makes the interface. When a step fails, nothing of it stays.
func open(w wanted) (_ carrier, err error) {
	k := &kernel{interfaceName: w.name}
	if k.wg, err = wgctrl.New(); err != nil {
		return nil, err
	}
	made := false
	r, err := openRoutes()
	if err != nil {
		_ = k.wg.Close()
		return nil, err
	}
	defer r.Close()
	defer func() {
		if err != nil {
			if made {
				_ = r.remove(k.index)
			}
			_ = k.wg.Close()
		}
	}()
	if err = k.clearOld(r); err != nil {
		return nil, err
	}
	if k.index, err = r.create(w.name); err != nil {
		return nil, err
	}
	made = true
	if err = k.configure(w.wireguard); err != nil {
		return nil, fmt.Errorf("the tunnel can't be configured: %w", err)
	}
	for _, a := range w.addresses {
		if err = r.address(k.index, a); err != nil {
			return nil, fmt.Errorf("the address %s can't be set: %w", a, err)
		}
	}
	if err = r.up(k.index, w.mtu); err != nil {
		return nil, fmt.Errorf("the interface %s can't be started: %w", w.name, err)
	}
	for _, p := range w.networks {
		if err = r.route(k.index, p); err != nil {
			return nil, err
		}
	}
	return k, nil
}

// clearOld removes an interface of this name that an earlier run left behind.
// Anything that isn't WireGuard belongs to somebody else and stays.
func (k *kernel) clearOld(r routes) error {
	i, err := net.InterfaceByName(k.interfaceName)
	if err != nil {
		return nil // there is none
	}
	if _, err := k.device(); err != nil {
		return fmt.Errorf("this computer has a network interface %s that isn't a WireGuard tunnel", k.interfaceName)
	}
	return r.remove(i.Index)
}

func (k *kernel) name() string { return k.interfaceName }

func (k *kernel) configure(c wgtypes.Config) error { return k.wg.ConfigureDevice(k.interfaceName, c) }

func (k *kernel) device() (*wgtypes.Device, error) { return k.wg.Device(k.interfaceName) }

func (k *kernel) close() error {
	defer k.wg.Close()
	r, err := openRoutes()
	if err != nil {
		return err
	}
	defer r.Close()
	return r.remove(k.index)
}
