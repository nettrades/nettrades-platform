//go:build !windows

package main

import (
	"fmt"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"runtime"
	"strconv"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/svcreg"
)

// platformMain: nothing special happens before command dispatch off Windows.
func platformMain([]string) (bool, int) { return false, 0 }

// platformCmd: no extra commands off Windows.
func platformCmd(string, []string) (int, bool) { return 0, false }

// serviceCmd installs or removes the per-user service (systemd user unit on
// Linux, LaunchAgent on macOS). Every external command is run with an
// argument array; nothing goes through a shell.
func serviceCmd(cmd string, args []string) int {
	var err error
	switch runtime.GOOS {
	case "linux":
		err = systemdService(cmd, args)
	case "darwin":
		err = launchdService(cmd, args)
	default:
		err = fmt.Errorf("service registration is not supported on %s", runtime.GOOS)
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "%s failed: %v\n", cmd, err)
		return 1
	}
	fmt.Printf("service %sed.\n", cmd)
	return 0
}

func runArgs(extra []string) []string { return append([]string{"run"}, extra...) }

func systemdService(cmd string, args []string) error {
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	dir := filepath.Join(home, ".config", "systemd", "user")
	unit := filepath.Join(dir, svcreg.SystemdUnitName)
	if cmd == "uninstall" {
		_ = exec.Command("systemctl", "--user", "disable", "--now", svcreg.SystemdUnitName).Run()
		if err := os.Remove(unit); err != nil && !os.IsNotExist(err) {
			return err
		}
		return exec.Command("systemctl", "--user", "daemon-reload").Run()
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	text, err := svcreg.SystemdUnit(exe, runArgs(args))
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	if err := os.WriteFile(unit, []byte(text), 0o644); err != nil {
		return err
	}
	for _, a := range [][]string{{"daemon-reload"}, {"enable", "--now", svcreg.SystemdUnitName}} {
		if out, err := exec.Command("systemctl", append([]string{"--user"}, a...)...).CombinedOutput(); err != nil {
			return fmt.Errorf("systemctl --user %v: %v: %s", a, err, out)
		}
	}
	return nil
}

func launchdService(cmd string, args []string) error {
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	u, err := user.Current()
	if err != nil {
		return err
	}
	if _, err := strconv.Atoi(u.Uid); err != nil {
		return fmt.Errorf("unexpected uid %q", u.Uid)
	}
	domain := "gui/" + u.Uid
	plist := filepath.Join(home, "Library", "LaunchAgents", svcreg.LaunchdFile)
	if cmd == "uninstall" {
		_ = exec.Command("launchctl", "bootout", domain+"/"+svcreg.LaunchdLabel).Run()
		if err := os.Remove(plist); err != nil && !os.IsNotExist(err) {
			return err
		}
		return nil
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	logPath := filepath.Join(home, "Library", "Logs", "NETTRADES-node.log")
	text, err := svcreg.LaunchdPlist(exe, runArgs(args), logPath)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(plist), 0o755); err != nil {
		return err
	}
	if err := os.WriteFile(plist, []byte(text), 0o644); err != nil {
		return err
	}
	_ = exec.Command("launchctl", "bootout", domain+"/"+svcreg.LaunchdLabel).Run() // ignore: may not be loaded
	if out, err := exec.Command("launchctl", "bootstrap", domain, plist).CombinedOutput(); err != nil {
		return fmt.Errorf("launchctl bootstrap: %v: %s", err, out)
	}
	return nil
}

// wireGuardBackend: the daemon does not manage WireGuard on Linux/macOS yet
// (wgctrl / wireguard-go are a follow-up). The API answers 501.
func wireGuardBackend(func(string, ...any)) api.WireGuard { return nil }
