//go:build windows

package main

import (
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/wgconf"
)

// wgBackend adapts WireGuardManager (wireguard_windows.go) to api.WireGuard.
// The config has already passed wgconf.Validate in the API handler.
type wgBackend struct{ logf func(string, ...any) }

func wireGuardBackend(logf func(string, ...any)) api.WireGuard { return wgBackend{logf: logf} }

func (b wgBackend) Status() (any, error) {
	wg, err := NewWireGuardManager()
	if err != nil {
		return nil, err
	}
	return wg.Status()
}

func (b wgBackend) Install(c wgconf.Config) error {
	if err := c.Validate(); err != nil { // defence in depth
		return err
	}
	wg, err := NewWireGuardManager()
	if err != nil {
		return err
	}
	cfg := &WireGuardConfig{
		PrivateKey: c.PrivateKey, Address: c.Address, DNS: c.DNS, MTU: c.MTU,
		PublicKey: c.PeerPublicKey, PresharedKey: c.PresharedKey, Endpoint: c.Endpoint,
		AllowedIPs: c.AllowedIPs, PersistentKeepalive: c.PersistentKeepalive,
	}
	if err := wg.WriteConfig(cfg); err != nil {
		return err
	}
	if err := wg.Install(); err != nil {
		return err
	}
	b.logf("WireGuard tunnel installed (endpoint %s)", c.Endpoint)
	return wg.Start()
}

func (b wgBackend) Start() error {
	wg, err := NewWireGuardManager()
	if err != nil {
		return err
	}
	return wg.Start()
}

func (b wgBackend) Stop() error {
	wg, err := NewWireGuardManager()
	if err != nil {
		return err
	}
	return wg.Stop()
}

func (b wgBackend) Uninstall() error {
	wg, err := NewWireGuardManager()
	if err != nil {
		return err
	}
	if err := wg.Uninstall(); err != nil {
		return err
	}
	_ = wg.DeleteConfig()
	return nil
}
