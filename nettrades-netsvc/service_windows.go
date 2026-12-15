//go:build windows

// =============================================================================
// FILE: nettrades-netsvc/service_windows.go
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
//     - keeps the WireGuard tunnel management (wireguard_windows.go) and the
//       named-pipe command channel that drives it.
//
//   REMOVED (issue #70): the WSL2 port-forwarding loop and every Windows
//   portproxy rule it managed, and the file-based drain handshake with the
//   Python spoke agent. The Node runs natively, so there is
//   no WSL NAT address to chase, and no Python process exists on a Node to
//   drain. PreShutdown now simply stops the daemon and llama-server cleanly.
//
//   SERVICE IDENTITY: the SCM name stays NETTRADESNetSvc because the
//   installer scripts (scripts/windows/install-netsvc.ps1, installer.nsh)
//   reference it; the display name is "NETTRADES Node".
//
//   TOKEN: the service runs as LocalSystem, whose DPAPI secrets the
//   interactive user cannot read. In service mode the API token is therefore
//   a file under C:\ProgramData\NETTRADES\node whose ACL is restricted to
//   SYSTEM, Administrators and the user named by `install --grant-user`.
//   (When the Launcher starts the daemon itself, as the user, the token is in
//   DPAPI instead; see internal/secrets.)
//
// BUILD:
//   GOOS=windows GOARCH=amd64 go build -ldflags "-s -w" -o nettrades-netsvc.exe .
//   The binary requires tunnel.dll and wireguard.dll next to it for
//   WireGuard. These are downloaded from
//   https://download.wireguard.com/wireguard-nt/ and built from the
//   embeddable-dll-service directory of wireguard-windows.
//
// WIREGUARD /SERVICE MODE:
//   When Windows starts the WireGuardTunnel$NETTRADES service it invokes this
//   binary with:
//       nettrades-netsvc.exe /service "C:\ProgramData\NETTRADES\wireguard\nettrades.conf"
//   We detect that before anything else and delegate to tunnel.dll's
//   WireGuardTunnelService function, which blocks until the SCM stops it.
//
// USAGE:
//   nettrades-netsvc.exe install [--grant-user DOMAIN\user]
//   nettrades-netsvc.exe uninstall | start | stop
//   nettrades-netsvc.exe run          run the daemon in the foreground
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
	"encoding/json"
	"fmt"
	"log"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"

	"golang.org/x/sys/windows/svc"
	"golang.org/x/sys/windows/svc/debug"
	"golang.org/x/sys/windows/svc/mgr"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/secrets"
)

// -----------------------------------------------------------------------------
// Constants
// -----------------------------------------------------------------------------

const (
	// ServiceName is the Windows service name registered with the SCM.
	// It must match the name used in installer.nsh and install-netsvc.ps1.
	ServiceName = "NETTRADESNetSvc"

	// ServiceDisplayName is the human-readable name shown in services.msc.
	ServiceDisplayName = "NETTRADES Node"

	// ServiceDescription is the description shown in services.msc.
	ServiceDescription = "Runs the NETTRADES Node: supervises llama-server, reports GPU telemetry, serves the local Launcher API and manages the WireGuard tunnel."

	// PipeName is the named pipe the Launcher connects to.
	// The full path is \\.\pipe\NETTRADESNetSvc.
	PipeName = "NETTRADESNetSvc"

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
//   sc.exe config <service> preshutdown= 30000
func (s *nettradesService) Execute(
	args []string,
	r <-chan svc.ChangeRequest,
	changes chan<- svc.Status,
) (ssec bool, errno uint32) {
	const cmdsAccepted = svc.AcceptStop | svc.AcceptShutdown | svc.AcceptPreShutdown

	// Tell the SCM we are starting.
	changes <- svc.Status{State: svc.StartPending}

	// The service's command line is `nettrades-netsvc.exe run --service ...`.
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

	// Start the named pipe server (WireGuard commands) in a goroutine.
	go runPipeServer()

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
//   https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags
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
// Named pipe server
// -----------------------------------------------------------------------------

// PipeCommand is the JSON structure received from the Launcher.
type PipeCommand struct {
	Command             string `json:"command"`
	PrivateKey          string `json:"private_key,omitempty"`
	Address             string `json:"address,omitempty"`
	DNS                 string `json:"dns,omitempty"`
	PeerPublicKey       string `json:"peer_public_key,omitempty"`
	PresharedKey        string `json:"preshared_key,omitempty"`
	Endpoint            string `json:"endpoint,omitempty"`
	AllowedIPs          string `json:"allowed_ips,omitempty"`
	PersistentKeepalive int    `json:"persistent_keepalive,omitempty"`
}

// PipeResponse is the JSON structure sent back to the Launcher.
type PipeResponse struct {
	Success bool        `json:"success"`
	Data    interface{} `json:"data,omitempty"`
	Error   string      `json:"error,omitempty"`
}

// runPipeServer starts the named pipe server and accepts connections
// from the Launcher in a loop.
func runPipeServer() {
	pipePath := `\\.\pipe\` + PipeName

	for {
		conn, err := net.Listen("unix", pipePath)
		if err != nil {
			logger.Printf("Could not listen on pipe: %v", err)
			time.Sleep(5 * time.Second)
			continue
		}

		// Accept one connection at a time.
		for {
			client, err := conn.Accept()
			if err != nil {
				logger.Printf("Pipe accept error: %v", err)
				break
			}

			// Handle the connection in a goroutine.
			go handlePipeConnection(client)
		}

		conn.Close()
	}
}

// handlePipeConnection reads a JSON command from the pipe, dispatches
// it to the appropriate handler, and writes the JSON response back.
func handlePipeConnection(conn net.Conn) {
	defer conn.Close()

	// Set a read deadline so a hung client does not block the server.
	conn.SetReadDeadline(time.Now().Add(30 * time.Second))

	decoder := json.NewDecoder(conn)
	var cmd PipeCommand
	if err := decoder.Decode(&cmd); err != nil {
		logger.Printf("Pipe decode error: %v", err)
		return
	}

	resp := dispatchCommand(cmd)

	encoder := json.NewEncoder(conn)
	if err := encoder.Encode(resp); err != nil {
		logger.Printf("Pipe encode error: %v", err)
	}
}

// dispatchCommand routes a PipeCommand to the appropriate handler.
func dispatchCommand(cmd PipeCommand) PipeResponse {
	switch cmd.Command {
	case "get-status":
		return handleGetStatus()
	case "wireguard-status":
		return handleWireGuardStatus()
	case "wireguard-install":
		return handleWireGuardInstall(cmd)
	case "wireguard-uninstall":
		return handleWireGuardUninstall()
	case "wireguard-start":
		return handleWireGuardStart()
	case "wireguard-stop":
		return handleWireGuardStop()
	default:
		return PipeResponse{
			Success: false,
			Error:   fmt.Sprintf("unknown command: %s", cmd.Command),
		}
	}
}
// handleGetStatus returns the current service status.
func handleGetStatus() PipeResponse {
	return PipeResponse{
		Success: true,
		Data:    map[string]interface{}{"status": "running"},
	}
}

// -----------------------------------------------------------------------------
// WireGuard command handlers
// -----------------------------------------------------------------------------

// handleWireGuardStatus returns the current state of the tunnel service.
func handleWireGuardStatus() PipeResponse {
	wg, err := NewWireGuardManager()
	if err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}
	st, err := wg.Status()
	if err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}
	return PipeResponse{Success: true, Data: st}
}

// handleWireGuardInstall writes the config, installs the tunnel service,
// and starts it. This is the main entry point for enabling WireGuard.
func handleWireGuardInstall(cmd PipeCommand) PipeResponse {
	wg, err := NewWireGuardManager()
	if err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}

	cfg := &WireGuardConfig{
		PrivateKey:          cmd.PrivateKey,
		Address:             cmd.Address,
		DNS:                 cmd.DNS,
		PublicKey:           cmd.PeerPublicKey,
		PresharedKey:        cmd.PresharedKey,
		Endpoint:            cmd.Endpoint,
		AllowedIPs:          cmd.AllowedIPs,
		PersistentKeepalive: cmd.PersistentKeepalive,
	}

	if err := wg.WriteConfig(cfg); err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}

	if err := wg.Install(); err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}

	if err := wg.Start(); err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}

	return PipeResponse{Success: true}
}

// handleWireGuardUninstall stops and removes the tunnel service.
func handleWireGuardUninstall() PipeResponse {
	wg, err := NewWireGuardManager()
	if err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}
	if err := wg.Uninstall(); err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}
	_ = wg.DeleteConfig()
	return PipeResponse{Success: true}
}

// handleWireGuardStart starts the tunnel service.
func handleWireGuardStart() PipeResponse {
	wg, err := NewWireGuardManager()
	if err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}
	if err := wg.Start(); err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}
	return PipeResponse{Success: true}
}

// handleWireGuardStop stops the tunnel service.
func handleWireGuardStop() PipeResponse {
	wg, err := NewWireGuardManager()
	if err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}
	if err := wg.Stop(); err != nil {
		return PipeResponse{Success: false, Error: err.Error()}
	}
	return PipeResponse{Success: true}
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
//   1. mgr.Config does NOT have a preshutdown timeout field. The timeout
//      is configured via ChangeServiceConfig2(SERVICE_CONFIG_PRESHUTDOWN_INFO).
//      The simplest way to do this from Go is to shell out to `sc.exe`,
//      which is what the Windows ecosystem expects.
//
//   2. Even with the timeout configured, the SCM will only deliver
//      SERVICE_CONTROL_PRESHUTDOWN if the service reports
//      SERVICE_ACCEPT_PRESHUTDOWN in its status. That is handled in
//      Execute() via the cmdsAccepted constant.
func installService(grantUser string) error {
	exepath, err := os.Executable()
	if err != nil {
		return err
	}

	// Create the token now (before the service ever runs) so that its ACL is
	// set before any secret is written to it.
	tokenFile := filepath.Join(ServiceDataDir, "token")
	if err := prepareTokenFile(tokenFile, grantUser); err != nil {
		return fmt.Errorf("prepare token file: %w", err)
	}

	m, err := mgr.Connect()
	if err != nil {
		return err
	}
	defer m.Disconnect()

	// Check if the service already exists.
	s, err := m.OpenService(ServiceName)
	if err == nil {
		s.Close()
		return fmt.Errorf("service %s already exists", ServiceName)
	}

	// Create the service. The arguments are appended to the binary path by
	// the SCM; Execute() parses them with parseRunArgs.
	s, err = m.CreateService(ServiceName, exepath, mgr.Config{
		DisplayName:      ServiceDisplayName,
		Description:      ServiceDescription,
		StartType:        mgr.StartAutomatic,
		ErrorControl:     mgr.ErrorNormal,
		ServiceStartName: "LocalSystem",
	},
		"run", "--service",
		"--data-dir", ServiceDataDir,
		"--token-file", tokenFile,
		"--log-file", filepath.Join(ServiceDataDir, "node.log"),
	)
	if err != nil {
		return err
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

// prepareTokenFile creates the service token if it does not exist and locks
// its ACL to SYSTEM and Administrators (full) plus grantUser (read).
func prepareTokenFile(path, grantUser string) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	if _, _, err := secrets.LoadOrCreate(secrets.FileStore{Path: path}); err != nil {
		return err
	}
	args := []string{path, "/inheritance:r",
		"/grant:r", "*S-1-5-18:(F)", // SYSTEM
		"/grant:r", "*S-1-5-32-544:(F)"} // Administrators
	if grantUser != "" {
		args = append(args, "/grant:r", grantUser+":(R)")
	}
	return runHidden("icacls", args...)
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

// stopService stops the service.
func stopService() error {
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
