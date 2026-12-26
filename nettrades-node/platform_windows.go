//go:build windows

package main

import (
	"fmt"
	"log"
	"os"
	"regexp"

	"golang.org/x/sys/windows/svc"
	"golang.org/x/sys/windows/svc/eventlog"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/install"
)

// platformMain handles the two Windows-only entry points that must be
// detected before normal command dispatch.
func platformMain(args []string) (bool, int) {
	// WireGuard tunnel service entry point. When Windows starts the
	// WireGuardTunnel$NETTRADES service it invokes this binary with:
	//
	//     nettrades-node.exe /service "C:\ProgramData\NETTRADES\wireguard\nettrades.conf"
	//
	// Delegate to tunnel.dll's WireGuardTunnelService, which blocks until the
	// SCM stops the service.
	if len(args) == 2 && args[0] == "/service" {
		if err := runTunnelService(args[1]); err != nil {
			fmt.Fprintf(os.Stderr, "WireGuard tunnel service failed: %v\n", err)
			return true, 1
		}
		return true, 0
	}

	// Started by the SCM as the Node service: `run --service ...`.
	if len(args) >= 1 && args[0] == "run" {
		isService, err := svc.IsWindowsService()
		if err != nil {
			log.Fatalf("Failed to determine if running as service: %v", err)
		}
		if isService {
			elog, err := eventlog.Open(ServiceName)
			if err != nil {
				log.Fatalf("Failed to open event log: %v", err)
			}
			defer elog.Close()
			if err := svc.Run(ServiceName, &nettradesService{elog: elog}); err != nil {
				log.Fatalf("Service failed: %v", err)
			}
			return true, 0
		}
	}
	return false, 0
}

var userRE = regexp.MustCompile(`^[A-Za-z0-9._\\ -]{1,100}$`)

// serviceCmd installs or removes the Windows service.
func serviceCmd(cmd string, args []string) int {
	switch cmd {
	case "install":
		user := ""
		for i := 0; i < len(args); i++ {
			if args[i] == "--grant-user" && i+1 < len(args) {
				user = args[i+1]
				i++
				continue
			}
			// The Windows service runs with fixed flags (installService), so
			// anything else, such as --role worker, would be dropped without
			// a word. Refuse it instead.
			fmt.Fprintf(os.Stderr, "install: on Windows the only flag is --grant-user, not %q\n", args[i])
			return 2
		}
		if user != "" && !userRE.MatchString(user) {
			fmt.Fprintln(os.Stderr, "install: --grant-user must look like DOMAIN\\user")
			return 2
		}
		if err := installService(user); err != nil {
			fmt.Fprintf(os.Stderr, "Install failed: %v\n", err)
			return 1
		}
		if err := startService(); err != nil {
			fmt.Fprintf(os.Stderr, "Installed, but start failed: %v\n", err)
			return 1
		}
		fmt.Println("Service installed and started.")
	case "uninstall":
		if err := stopService(ServiceName); err != nil {
			fmt.Fprintf(os.Stderr, "Stop failed: %v\n", err)
		}
		if err := removeService(); err != nil {
			fmt.Fprintf(os.Stderr, "Uninstall failed: %v\n", err)
			return 1
		}
		// Remove the installed binaries; models and the data directory stay.
		if bin, err := install.BinDir("windows", "", "", os.Getenv("ProgramFiles")); err == nil {
			_ = os.RemoveAll(bin)
		}
		fmt.Println("Service uninstalled.")
	}
	return 0
}

// platformCmd: Windows also has start and stop.
func platformCmd(cmd string, _ []string) (int, bool) {
	switch cmd {
	case "start":
		if err := startService(); err != nil {
			fmt.Fprintf(os.Stderr, "Start failed: %v\n", err)
			return 1, true
		}
		fmt.Println("Service started.")
		return 0, true
	case "stop":
		if err := stopService(ServiceName); err != nil {
			fmt.Fprintf(os.Stderr, "Stop failed: %v\n", err)
			return 1, true
		}
		fmt.Println("Service stopped.")
		return 0, true
	}
	return 0, false
}
