//go:build windows

// =============================================================================
// FILE: nettrades-node/service_windows.go
// PURPOSE:
//   Windows service host for the NETTRADES Node daemon (issue #70, ADR-030).
//
//   The daemon itself (llama-server supervision, GPU telemetry, the loopback
//   HTTP API, model downloads) is platform neutral and lives in daemon.go and
//   internal/. This file only adapts it to the Windows Service Control
//   Manager:
//     - runs the daemon when the SCM starts the service and stops it, with
//       llama-server, on Stop / Shutdown / PreShutdown;
//     - installs / removes / starts / stops the service ("NETTRADES Node");
//     - keeps the WireGuard tunnel management (wireguard_windows.go), now
//       driven through the authenticated loopback API (/v1/wireguard/*,
//       wireguard_api_windows.go). The old named-pipe channel was removed: it
//       called net.Listen("unix", `\\.\pipe\...`), which Go does not support
//       for Windows named pipes, so it never accepted a connection.
//
//   REMOVED (issue #70): the WSL2 port-forwarding loop and every Windows
//   port-forwarding rule it managed, and the file-based drain handshake with
//   the Python spoke agent. The Node runs natively, so there is
//   no WSL NAT address to chase, and no Python process exists on a Node to
//   drain. PreShutdown now simply stops the daemon and llama-server cleanly.
//
//   SERVICE IDENTITY: the SCM name is NETTRADESNode, which the installer
//   scripts (scripts/windows/install-node.ps1, installer.nsh) reference; the
//   display name is "NETTRADES Node". install removes the service under its
//   earlier name, NETTRADESNetSvc.
//
//   TOKEN: the service runs as LocalSystem, whose DPAPI secrets the
//   interactive user cannot read. In service mode the API token is therefore
//   a file under C:\ProgramData\NETTRADES\node. install locks that
//   directory BEFORE any secret is written (token_acl_windows.go):
//   owner Administrators, protected DACL = SYSTEM and Administrators full,
//   the user named by `install --grant-user` read, nobody else; then it
//   always writes a NEW token, so a file planted earlier by another user is
//   never trusted. At service start the daemon re-checks the token file's
//   owner and refuses to run if it is not SYSTEM or Administrators.
//   (When the Launcher starts the daemon itself, as the user, the token is in
//   DPAPI instead; see internal/secrets.)
//
// BUILD:
//   GOOS=windows GOARCH=amd64 go build -ldflags "-s -w" -o nettrades-node.exe .
//   The binary requires tunnel.dll and wireguard.dll next to it for
//   WireGuard. These are downloaded from
//   https://download.wireguard.com/wireguard-nt/ and built from the
//   embeddable-dll-service directory of wireguard-windows.
//
// WIREGUARD /SERVICE MODE:
//   When Windows starts the WireGuardTunnel$NETTRADES service it invokes this
//   binary with:
//       nettrades-node.exe /service "C:\ProgramData\NETTRADES\wireguard\nettrades.conf"
//   We detect that before anything else and delegate to tunnel.dll's
//   WireGuardTunnelService function, which blocks until the SCM stops it.
//
// USAGE:
//   nettrades-node.exe install [--grant-user DOMAIN\user]
//   nettrades-node.exe uninstall | start | stop
//   nettrades-node.exe run          run the daemon in the foreground
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
// Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
// upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
// THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
// Distributed WITHOUT ANY WARRANTY.
//
// =============================================================================

package main

import (
	"context"
	"fmt"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"

	"golang.org/x/sys/windows/svc"
	"golang.org/x/sys/windows/svc/debug"
	"golang.org/x/sys/windows/svc/mgr"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/install"
)

// -----------------------------------------------------------------------------
// Constants
// -----------------------------------------------------------------------------

const (
	// ServiceName is the Windows service name registered with the SCM.
	// It must match the name used in installer.nsh and install-node.ps1.
	ServiceName = "NETTRADESNode"

	// earlierServiceName is what the service was called until December 2026.
	// Two services would want the same port and data folder.
	earlierServiceName = "NETTRADESNetSvc"

	// ServiceDisplayName is the human-readable name shown in services.msc.
	ServiceDisplayName = "NETTRADES Node"

	// ServiceDescription is the description shown in services.msc.
	ServiceDescription = "Runs the NETTRADES Node: supervises llama-server, reports GPU telemetry, serves the local Launcher API and manages the WireGuard tunnel."

	// ServiceDataDir holds the service's models, logs and token file.
	ServiceDataDir = `C:\ProgramData\NETTRADES\node`

	// PreshutdownTimeoutMs is the preshutdown window requested from the
	// SCM. It only has to cover stopping llama-server (supervisor
	// StopTimeout is 10s) plus a margin.
	PreshutdownTimeoutMs = 30000
)

// -----------------------------------------------------------------------------
// Global state
// -----------------------------------------------------------------------------

// logger writes to the log file in service mode. Initialised by initLogging.
// It is never nil: it starts as a stderr logger so early code cannot panic.
var logger = log.New(os.Stderr, "", log.LstdFlags)

// -----------------------------------------------------------------------------
// Windows service implementation
// -----------------------------------------------------------------------------

// nettradesService implements the svc.Handler interface.
type nettradesService struct {
	elog debug.Log
}

// Execute is called by the SCM when the service starts, stops, is
// interrogated, or receives a preshutdown notification. It runs until
// the service is stopped.
//
// The command set includes svc.AcceptPreShutdown. For PRESHUTDOWN to
// actually be delivered by the SCM, the service must also be configured
// with SERVICE_CONFIG_PRESHUTDOWN_INFO via ChangeServiceConfig2. That
// is done at install time by installService(), which runs
//
//	sc.exe config <service> preshutdown= 30000
func (s *nettradesService) Execute(
	args []string,
	r <-chan svc.ChangeRequest,
	changes chan<- svc.Status,
) (ssec bool, errno uint32) {
	const cmdsAccepted = svc.AcceptStop | svc.AcceptShutdown | svc.AcceptPreShutdown

	// Tell the SCM we are starting.
	changes <- svc.Status{State: svc.StartPending}

	// The service's command line is `nettrades-node.exe run --service ...`.
	// Parse the same flags as the interactive `run` command.
	opts, err := parseRunArgs(os.Args[2:])
	if err != nil {
		s.elog.Error(1, fmt.Sprintf("bad service arguments: %v", err))
		return false, 1
	}
	if err := initLogging(opts.LogFile); err != nil {
		// If we cannot open the log file, write to the event log and
		// continue. The service must still start so the SCM does not
		// mark it as failed.
		s.elog.Error(1, fmt.Sprintf("Could not open log file: %v", err))
	}
	opts.Logf = logger.Printf

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	// The daemon: supervisor + GPU telemetry + loopback API.
	daemonDone := make(chan error, 1)
	go func() { daemonDone <- runDaemon(ctx, opts) }()

	// Tell the SCM we are running.
	changes <- svc.Status{State: svc.Running, Accepts: cmdsAccepted}
	logger.Println("NETTRADES Node service started.")

loop:
	for {
		select {
		case err := <-daemonDone:
			// The daemon exited by itself (for example POST /v1/shutdown).
			logger.Printf("daemon exited: %v", err)
			break loop
		case c := <-r:
			switch c.Cmd {
			case svc.Interrogate:
				changes <- c.CurrentStatus
			case svc.PreShutdown:
				// Delivered early in the shutdown sequence, before
				// Stop/Shutdown, while the GPU drivers are still up.
				// Stop llama-server now; wait for Stop/Shutdown to
				// arrive so the SCM sees the service respond normally.
				logger.Println("Preshutdown requested by SCM: stopping daemon.")
				cancel()
			case svc.Stop, svc.Shutdown:
				logger.Println("Stop/shutdown requested by SCM.")
				break loop
			}
		}
	}

	// Tell the SCM we are stopping.
	changes <- svc.Status{State: svc.StopPending}
	logger.Println("NETTRADES Node service stopping.")
	cancel()
	select {
	case <-daemonDone:
	case <-time.After(30 * time.Second):
		logger.Println("Daemon did not stop in time.")
	}

	logger.Println("NETTRADES Node service stopped.")
	return
}

// -----------------------------------------------------------------------------
// runHidden
// -----------------------------------------------------------------------------
// Runs an external Windows command with the CREATE_NO_WINDOW creation flag
// so that no console window is displayed. Used by restrictToSystemAndAdmins
// in wireguard.go to invoke icacls.
//
// We deliberately do not use os/exec.CommandContext here — there is no
// caller-provided context and the commands this helper runs are short-lived
// and non-hanging (icacls on a single file). A future enhancement could add
// a timeout via exec.CommandContext if a hung icacls is ever observed.
//
// The CREATE_NO_WINDOW flag (0x08000000) is a Windows process-creation
// constant. It is not exposed in the Go standard library's os/exec package
// as a named constant, so we define it here. See:
//
//	https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags
//
// -----------------------------------------------------------------------------
func runHidden(name string, args ...string) error {
	cmd := exec.Command(name, args...)
	cmd.SysProcAttr = &syscall.SysProcAttr{
		CreationFlags: 0x08000000, // CREATE_NO_WINDOW
	}
	// Discard stdout and stderr; the caller only cares about the exit
	// status. If a diagnostic is ever needed, wrap the returned error
	// with the command name and arguments.
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("%s %v: %w", name, args, err)
	}
	return nil
}

// -----------------------------------------------------------------------------
// Logging
// -----------------------------------------------------------------------------

// initLogging opens the log file and initializes the logger. If path is empty
// the default is C:\ProgramData\NETTRADES\node\node.log. The directory is
// created if it does not exist.
func initLogging(path string) error {
	if path == "" {
		path = filepath.Join(ServiceDataDir, "node.log")
	}
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		return fmt.Errorf("could not create log directory: %w", err)
	}
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0644)
	if err != nil {
		return fmt.Errorf("could not open log file: %w", err)
	}
	logger = log.New(f, "", log.LstdFlags)
	return nil
}

// -----------------------------------------------------------------------------
// Service management (install / uninstall / start / stop)
// -----------------------------------------------------------------------------

// installService registers the service with the SCM and configures the
// preshutdown timeout. grantUser, if not empty, is given read access to the
// API token file so the interactive Launcher can authenticate to the daemon.
//
// Two steps that are easy to miss:
//
//  1. mgr.Config does NOT have a preshutdown timeout field. The timeout
//     is configured via ChangeServiceConfig2(SERVICE_CONFIG_PRESHUTDOWN_INFO).
//     The simplest way to do this from Go is to shell out to `sc.exe`,
//     which is what the Windows ecosystem expects.
//
//  2. Even with the timeout configured, the SCM will only deliver
//     SERVICE_CONTROL_PRESHUTDOWN if the service reports
//     SERVICE_ACCEPT_PRESHUTDOWN in its status. That is handled in
//     Execute() via the cmdsAccepted constant.
func installService(grantUser string) error {
	self, err := os.Executable()
	if err != nil {
		return err
	}

	// Stop an existing service first: its files are about to be replaced.
	_ = stopService(ServiceName)
	if err := removeEarlierService(); err != nil {
		return err
	}

	// Copy the bundle (daemon, llama-server + DLLs, WireGuard DLLs) to
	// %ProgramFiles%\NETTRADES\Node so the service never runs from the
	// Launcher's per-user app folder, which the Launcher's updater replaces
	// (internal/install).
	bin, err := install.BinDir("windows", "", "", os.Getenv("ProgramFiles"))
	if err != nil {
		return err
	}
	if err := install.Bundle(filepath.Dir(self), bin, Version); err != nil {
		return fmt.Errorf("copy bundle to %s: %w", bin, err)
	}
	exepath := filepath.Join(bin, filepath.Base(self))
	serviceArgs := []string{"run", "--service",
		"--data-dir", ServiceDataDir,
		"--token-file", filepath.Join(ServiceDataDir, "token"),
		"--log-file", filepath.Join(ServiceDataDir, "node.log"),
	}
	if ls := filepath.Join(bin, "llama-server.exe"); fileExistsWin(ls) {
		serviceArgs = append(serviceArgs, "--server-bin", ls)
	}

	// Lock the data directory and write a fresh token before the service
	// ever runs (token_acl_windows.go).
	tokenFile := filepath.Join(ServiceDataDir, "token")
	if err := prepareServiceToken(ServiceDataDir, tokenFile, grantUser); err != nil {
		return fmt.Errorf("prepare token file: %w", err)
	}

	m, err := mgr.Connect()
	if err != nil {
		return err
	}
	defer m.Disconnect()

	// Install is idempotent: an existing service (an older version) is
	// re-pointed at the new binary and arguments instead of failing.
	var s *mgr.Service
	if existing, err := m.OpenService(ServiceName); err == nil {
		s = existing
		cfg, err := s.Config()
		if err != nil {
			s.Close()
			return err
		}
		cfg.BinaryPathName = commandLine(exepath, serviceArgs)
		cfg.DisplayName, cfg.Description = ServiceDisplayName, ServiceDescription
		cfg.StartType, cfg.ServiceStartName = mgr.StartAutomatic, "LocalSystem"
		if err := s.UpdateConfig(cfg); err != nil {
			s.Close()
			return fmt.Errorf("update existing service: %w", err)
		}
	} else {
		// The arguments are appended to the binary path by the SCM;
		// Execute() parses them with parseRunArgs.
		s, err = m.CreateService(ServiceName, exepath, mgr.Config{
			DisplayName:      ServiceDisplayName,
			Description:      ServiceDescription,
			StartType:        mgr.StartAutomatic,
			ErrorControl:     mgr.ErrorNormal,
			ServiceStartName: "LocalSystem",
		}, serviceArgs...)
		if err != nil {
			return err
		}
	}
	defer s.Close()

	// Configure restart-on-failure.
	s.SetRecoveryActions([]mgr.RecoveryAction{
		{Type: mgr.ServiceRestart, Delay: 60 * time.Second},
		{Type: mgr.ServiceRestart, Delay: 60 * time.Second},
		{Type: mgr.ServiceRestart, Delay: 60 * time.Second},
	}, 86400)

	// Configure the preshutdown timeout. This is the step that actually
	// enables PRESHUTDOWN delivery (see the comment above). We use sc.exe
	// rather than syscall gymnastics because sc.exe is the standard Windows
	// tool and the failure mode (exit code + stderr) is clear. If this fails
	// we warn but do not abort: the service still runs; only the early
	// llama-server stop on Windows shutdown is degraded.
	psCmd := exec.Command(
		"sc.exe", "config", ServiceName,
		"preshutdown=", fmt.Sprintf("%d", PreshutdownTimeoutMs),
	)
	psCmd.SysProcAttr = &syscall.SysProcAttr{
		CreationFlags: 0x08000000, // CREATE_NO_WINDOW
	}
	if out, err := psCmd.CombinedOutput(); err != nil {
		fmt.Printf(
			"WARNING: failed to set preshutdown timeout: %v - %s\n"+
				"The service is installed but will not receive PRESHUTDOWN "+
				"on Windows shutdown. Run manually:\n"+
				"  sc.exe config %s preshutdown= %d\n",
			err, string(out), ServiceName, PreshutdownTimeoutMs,
		)
	} else {
		fmt.Printf(
			"Configured preshutdown timeout: %dms\n",
			PreshutdownTimeoutMs,
		)
	}

	return nil
}

// commandLine quotes exe and args the way CreateService does.
func commandLine(exe string, args []string) string {
	out := syscall.EscapeArg(exe)
	for _, a := range args {
		out += " " + syscall.EscapeArg(a)
	}
	return out
}

func fileExistsWin(p string) bool {
	fi, err := os.Stat(p)
	return err == nil && fi.Mode().IsRegular()
}

// removeService removes the service from the SCM.
func removeService() error {
	m, err := mgr.Connect()
	if err != nil {
		return err
	}
	defer m.Disconnect()

	s, err := m.OpenService(ServiceName)
	if err != nil {
		return fmt.Errorf("service %s is not installed", ServiceName)
	}
	defer s.Close()

	return s.Delete()
}

// startService starts the service.
func startService() error {
	m, err := mgr.Connect()
	if err != nil {
		return err
	}
	defer m.Disconnect()

	s, err := m.OpenService(ServiceName)
	if err != nil {
		return err
	}
	defer s.Close()

	return s.Start()
}

// removeEarlierService stops and removes the service under its earlier name,
// if this computer has it.
func removeEarlierService() error {
	m, err := mgr.Connect()
	if err != nil {
		return err
	}
	defer m.Disconnect()
	s, err := m.OpenService(earlierServiceName)
	if err != nil {
		return nil // not here
	}
	defer s.Close()
	_ = stopService(earlierServiceName)
	if err := s.Delete(); err != nil {
		return fmt.Errorf("remove the service %s: %w", earlierServiceName, err)
	}
	return nil
}

// stopService stops the service with that name.
func stopService(name string) error {
	m, err := mgr.Connect()
	if err != nil {
		return err
	}
	defer m.Disconnect()

	s, err := m.OpenService(name)
	if err != nil {
		return err
	}
	defer s.Close()

	status, err := s.Control(svc.Stop)
	if err != nil {
		return err
	}

	timeout := time.Now().Add(10 * time.Second)
	for status.State != svc.Stopped {
		if time.Now().After(timeout) {
			return fmt.Errorf("timeout waiting for service to stop")
		}
		time.Sleep(300 * time.Millisecond)
		status, err = s.Query()
		if err != nil {
			return err
		}
	}
	return nil
}
