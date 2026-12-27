// =============================================================================
// FILE: nettrades-node/wireguard_linux.go
// PURPOSE:
//   `nettrades-node wireguard`: the encrypted connection from this computer to
//   its Coordinator over the internet, on Linux (ADR-009, #101). WireGuard is
//   part of this program and of the kernel; nothing else must be installed.
//
//     key                        make this computer's key, the first time, and
//                                show the public half: what the Coordinator's
//                                administrator needs to let it in
//     install --config-file FILE set the tunnel up from the administrator's
//                                configuration ("-": standard input), start it
//                                now and with the computer
//     status                     how the connection is
//     start | stop               until the next start of the computer: stop
//     uninstall                  remove all of it, the key too
//     run                        what the service runs
//
//   The tunnel is a service of its own, nettrades-wireguard, as on Windows:
//   only it has the right to change the network, and no other. The NODE's own
//   service often belongs to a person and has no such right. So everything but
//   status needs root, and the API of a NODE without root says which command
//   to run.
//
// FILES (root only, but for the last):
//   /etc/nettrades/wireguard/private.key   this computer's key. It never leaves
//                                          the computer and is never shown.
//   /etc/nettrades/wireguard/tunnel.json   the checked configuration
//   /opt/nettrades/wireguard/nettrades-node  the program the service runs: a
//                                          copy that only root can change
//   /run/nettrades-wireguard/status.json   how the connection is; no secret
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgconf"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgtunnel"
)

const wireguardUnit = "nettrades-wireguard.service"

// Where it all is. Tests use their own places.
var (
	wireguardDir        = "/etc/nettrades/wireguard"
	wireguardProgramDir = "/opt/nettrades/wireguard"
	wireguardUnitPath   = "/etc/systemd/system/" + wireguardUnit
	wireguardStatusFile = "/run/nettrades-wireguard/status.json"
)

func wireguardFile(name string) string { return filepath.Join(wireguardDir, name) }

const (
	wireguardKeyFile  = "private.key"
	wireguardConfFile = "tunnel.json"
)

// The service has one right, CAP_NET_ADMIN, and sees none of the person's
// files. Type=notify: it counts as started once the tunnel is up, so a service
// that needs the tunnel can wait for it.
const wireguardUnitText = `# Written by: nettrades-node wireguard install
[Unit]
Description=NETTRADES encrypted connection to the Coordinator (WireGuard)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=notify
ExecStart=%s wireguard run
Restart=always
RestartSec=10
RuntimeDirectory=nettrades-wireguard
RuntimeDirectoryMode=0755
UMask=0077

CapabilityBoundingSet=CAP_NET_ADMIN
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectClock=yes
ProtectControlGroups=yes
ProtectHostname=yes
ProtectKernelLogs=yes
ProtectKernelTunables=yes
RestrictAddressFamilies=AF_NETLINK AF_INET AF_INET6 AF_UNIX
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM

[Install]
WantedBy=multi-user.target
`

func wireguardCmd(args []string, in io.Reader, out io.Writer) int {
	what := ""
	if len(args) > 0 {
		what, args = args[0], args[1:]
	}
	fs := flag.NewFlagSet("wireguard "+what, flag.ContinueOnError)
	file := ""
	if what == "install" || what == "check" {
		fs.StringVar(&file, "config-file", "", `the configuration from the Coordinator's administrator ("-": standard input)`)
	}
	if err := fs.Parse(args); err != nil {
		return 2
	}
	var err error
	switch {
	case fs.NArg() > 0:
		err = fmt.Errorf("%q isn't expected here", fs.Arg(0))
	case what == "status":
		err = wireguardShow(out)
	case what == "check":
		_, err = wireguardRead(file, in)
	case !isRoot():
		err = needsRoot("wireguard " + what)
	case what == "key":
		var key wgtypes.Key
		if key, err = wireguardKey(); err == nil {
			fmt.Fprintln(out, key.PublicKey())
		}
	case what == "install":
		var c wgconf.Config
		if c, err = wireguardRead(file, in); err == nil {
			err = wireguardInstall(c)
		}
		if err == nil {
			fmt.Fprintln(out, "The tunnel is up and starts with the computer. How it is: nettrades-node wireguard status")
		}
	case what == "start" || what == "stop":
		err = wireguardSwitch(what)
	case what == "uninstall":
		err = wireguardUninstall()
	case what == "run":
		err = wireguardRun()
	default:
		fmt.Fprintln(os.Stderr, "usage: nettrades-node wireguard key | install --config-file FILE | check --config-file FILE | status | start | stop | uninstall")
		return 2
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "wireguard:", err)
		return 1
	}
	return 0
}

func needsRoot(command string) error {
	self, err := os.Executable()
	if err != nil {
		self = "nettrades-node"
	}
	return fmt.Errorf("%w: sudo %s %s", api.ErrNeedsAdministrator, self, command)
}

// ---- the key ------------------------------------------------------------------

// wireguardKey gives this computer's private key, made the first time.
func wireguardKey() (wgtypes.Key, error) {
	b, err := os.ReadFile(wireguardFile(wireguardKeyFile))
	if err == nil {
		key, err := wgtypes.ParseKey(strings.TrimSpace(string(b)))
		if err != nil {
			return key, fmt.Errorf("%s is damaged. Remove it, and give the administrator the new key", wireguardFile(wireguardKeyFile))
		}
		return key, nil
	}
	if !errors.Is(err, os.ErrNotExist) {
		return wgtypes.Key{}, err
	}
	key, err := wgtypes.GeneratePrivateKey()
	if err != nil {
		return key, err
	}
	return key, wireguardSave(wireguardKeyFile, []byte(key.String()+"\n"))
}

// wireguardSave writes a file for root only, whole or not at all.
func wireguardSave(name string, content []byte) error {
	if err := os.MkdirAll(wireguardDir, 0o700); err != nil {
		return err
	}
	if err := os.Chmod(wireguardDir, 0o700); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(wireguardDir, ".new-*") // 0600
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	_, err = tmp.Write(content)
	if err == nil {
		err = tmp.Sync()
	}
	if e := tmp.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	return os.Rename(tmp.Name(), wireguardFile(name))
}

// ---- the configuration ----------------------------------------------------------

// wireguardRead reads and checks a configuration file. A file that others can
// read is refused: it can hold a key.
func wireguardRead(file string, in io.Reader) (wgconf.Config, error) {
	var c wgconf.Config
	switch file {
	case "":
		return c, errors.New("--config-file is missing: the configuration from the Coordinator's administrator")
	case "-":
	default:
		f, err := os.Open(file)
		if err != nil {
			return c, err
		}
		defer f.Close()
		info, err := f.Stat()
		if err != nil {
			return c, err
		}
		if info.Mode().Perm()&0o077 != 0 {
			return c, fmt.Errorf("others can read %s. Run: chmod 600 %s", file, file)
		}
		in = f
	}
	b, err := io.ReadAll(io.LimitReader(in, 1<<15))
	if err != nil {
		return c, err
	}
	if c, err = wgconf.Parse(string(b)); err != nil {
		return c, err
	}
	return c, wireguardCheck(c)
}

// wireguardCheck checks a configuration that may leave out the private key.
func wireguardCheck(c wgconf.Config) error {
	if c.PrivateKey == "" {
		c.PrivateKey = wgtypes.Key{}.String() // the place of the key made here
	}
	return wgtunnel.Check(c)
}

// ---- the service ----------------------------------------------------------------

func wireguardInstalled() bool {
	_, err := os.Stat(wireguardUnitPath)
	return err == nil
}

func wireguardInstall(c wgconf.Config) error {
	if err := wireguardCheck(c); err != nil {
		return err
	}
	if c.PrivateKey != "" {
		// The administrator made the key. It is kept in one place only.
		if err := wireguardSave(wireguardKeyFile, []byte(c.PrivateKey+"\n")); err != nil {
			return err
		}
		c.PrivateKey = ""
	} else if _, err := wireguardKey(); err != nil {
		return err
	}
	b, err := json.MarshalIndent(c, "", "  ")
	if err != nil {
		return err
	}
	if err := wireguardSave(wireguardConfFile, b); err != nil {
		return err
	}
	program, err := wireguardProgram()
	if err != nil {
		return fmt.Errorf("the program can't be copied for the service: %w", err)
	}
	if err := os.WriteFile(wireguardUnitPath, fmt.Appendf(nil, wireguardUnitText, program), 0o644); err != nil {
		return err
	}
	for _, a := range [][]string{{"daemon-reload"}, {"enable", wireguardUnit}, {"restart", wireguardUnit}} {
		if err := wireguardSystemctl(a...); err != nil {
			return err
		}
	}
	return nil
}

// wireguardProgram copies this program to where only root can change it: the
// NODE of a person is in that person's folder, and root must not run that.
func wireguardProgram() (string, error) {
	self, err := os.Executable()
	if err != nil {
		return "", err
	}
	to := filepath.Join(wireguardProgramDir, "nettrades-node")
	if same, _ := filepath.EvalSymlinks(self); same == to {
		return to, nil
	}
	if err := os.MkdirAll(wireguardProgramDir, 0o755); err != nil {
		return "", err
	}
	from, err := os.Open(self)
	if err != nil {
		return "", err
	}
	defer from.Close()
	tmp, err := os.CreateTemp(wireguardProgramDir, ".new-*")
	if err != nil {
		return "", err
	}
	defer os.Remove(tmp.Name())
	_, err = io.Copy(tmp, from)
	if err == nil {
		err = tmp.Chmod(0o755)
	}
	if e := tmp.Close(); err == nil {
		err = e
	}
	if err != nil {
		return "", err
	}
	return to, os.Rename(tmp.Name(), to)
}

func wireguardSystemctl(args ...string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	if out, err := systemctl(ctx, args...); err != nil {
		return fmt.Errorf("systemctl %s: %v %s(see: journalctl -u nettrades-wireguard -n 20)", strings.Join(args, " "), err, out)
	}
	return nil
}

func wireguardSwitch(what string) error {
	if !wireguardInstalled() {
		return errors.New("there is no tunnel on this computer yet")
	}
	return wireguardSystemctl(what, wireguardUnit)
}

func wireguardUninstall() error {
	if wireguardInstalled() {
		if err := wireguardSystemctl("disable", "--now", wireguardUnit); err != nil {
			return err
		}
	}
	if err := os.Remove(wireguardUnitPath); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	if err := wireguardSystemctl("daemon-reload"); err != nil {
		return err
	}
	return errors.Join(os.RemoveAll(wireguardDir), os.RemoveAll(wireguardProgramDir))
}

// wireguardRun is the service.
func wireguardRun() error {
	b, err := os.ReadFile(wireguardFile(wireguardConfFile))
	if err != nil {
		return err
	}
	var c wgconf.Config
	if err := json.Unmarshal(b, &c); err != nil {
		return fmt.Errorf("%s is damaged: %w", wireguardFile(wireguardConfFile), err)
	}
	key, err := wireguardKey()
	if err != nil {
		return err
	}
	c.PrivateKey = key.String()
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	logf := func(format string, a ...any) { fmt.Printf(format+"\n", a...) }
	return wgtunnel.Run(ctx, c, wireguardStatusFile, tellSystemd, logf)
}

// tellSystemd says that the service is ready (sd_notify).
func tellSystemd() {
	name := os.Getenv("NOTIFY_SOCKET")
	if name == "" {
		return
	}
	c, err := net.DialUnix("unixgram", nil, &net.UnixAddr{Name: name, Net: "unixgram"})
	if err != nil {
		return
	}
	defer c.Close()
	_, _ = c.Write([]byte("READY=1"))
}

// ---- status -----------------------------------------------------------------------

func wireguardShow(out io.Writer) error {
	s, err := wgtunnel.ReadStatus(wireguardStatusFile, wireguardInstalled(), time.Now())
	if err != nil {
		return err
	}
	switch {
	case !s.Installed:
		fmt.Fprintln(out, "There is no tunnel on this computer.")
		return nil
	case !s.Running:
		fmt.Fprintln(out, "The tunnel is installed, but it isn't running. Why: journalctl -u nettrades-wireguard -n 20")
		return nil
	case s.Connected:
		fmt.Fprintf(out, "Connected to the Coordinator at %s\n", s.Endpoint)
	case s.LastHandshake == nil:
		fmt.Fprintf(out, "Not connected yet: the Coordinator at %s has not answered. If it stays so, check that it knows this computer's key.\n", s.Endpoint)
	default:
		fmt.Fprintf(out, "Not connected: the Coordinator at %s last answered at %s\n", s.Endpoint, s.LastHandshake.Local().Format("2 January 15:04"))
	}
	fmt.Fprintf(out, "  This computer:  %s\n  Behind it:      %s\n  Public key:     %s\n  Received/sent:  %d / %d bytes\n",
		s.Address, s.Network, s.PublicKey, s.ReceivedBytes, s.SentBytes)
	if s.Note != "" {
		fmt.Fprintln(out, "  "+s.Note)
	}
	return nil
}

// ---- the API ------------------------------------------------------------------------

type wgBackend struct{ logf func(string, ...any) }

func wireGuardBackend(logf func(string, ...any)) api.WireGuard { return wgBackend{logf} }

func (wgBackend) Status() (any, error) {
	return wgtunnel.ReadStatus(wireguardStatusFile, wireguardInstalled(), time.Now())
}

func (b wgBackend) Install(c wgconf.Config) error {
	if !isRoot() {
		return needsRoot("wireguard install --config-file FILE")
	}
	if err := wireguardInstall(c); err != nil {
		return err
	}
	b.logf("WireGuard tunnel installed (endpoint %s)", c.Endpoint)
	return nil
}

func (wgBackend) change(what string, do func() error) error {
	if !isRoot() {
		return needsRoot("wireguard " + what)
	}
	return do()
}

func (b wgBackend) Start() error {
	return b.change("start", func() error { return wireguardSwitch("start") })
}

func (b wgBackend) Stop() error {
	return b.change("stop", func() error { return wireguardSwitch("stop") })
}

func (b wgBackend) Uninstall() error { return b.change("uninstall", wireguardUninstall) }
