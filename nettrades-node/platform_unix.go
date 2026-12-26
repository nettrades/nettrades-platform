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

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/install"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/svcreg"
)

// platformMain: nothing special happens before command dispatch off Windows.
func platformMain([]string) (bool, int) { return false, 0 }

// platformCmd: no extra commands off Windows.
func platformCmd(string, []string) (int, bool) { return 0, false }

// serviceCmd installs or removes the per-user service (systemd user unit on
// Linux, LaunchAgent on macOS). Every external command is run with an
// argument array; nothing goes through a shell.
func serviceCmd(cmd string, args []string) int {
	// Check the run flags before the running service is stopped, so a
	// mistake leaves the installed service as it was.
	if cmd == "install" {
		if err := checkInstallFlags(args); err != nil {
			fmt.Fprintln(os.Stderr, "install:", err)
			return 2
		}
	}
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
	fmt.Printf("service %s complete.\n", cmd)
	return 0
}

// checkInstallFlags runs installRunArgs against the running bundle.
func checkInstallFlags(args []string) error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	if self, err = filepath.EvalSymlinks(self); err != nil {
		return err
	}
	_, err = installRunArgs(filepath.Dir(self), args, fileExists)
	return err
}

// stableInstall stops nothing itself; it copies the bundle (the directory
// holding this executable: daemon, llama-server, libraries) to the stable
// per-user location and returns the ExecStart command for the unit.
func stableInstall(extra []string) (exe string, args []string, err error) {
	self, err := os.Executable()
	if err != nil {
		return "", nil, err
	}
	if self, err = filepath.EvalSymlinks(self); err != nil {
		return "", nil, err
	}
	home, _ := os.UserHomeDir()
	bin, err := install.BinDir(runtime.GOOS, home, os.Getenv("XDG_DATA_HOME"), "")
	if err != nil {
		return "", nil, err
	}
	// Check the run flags before anything is copied or stopped. rpc-server
	// is looked for in the running bundle, which is what is about to be
	// copied to bin (install_args.go).
	src := filepath.Dir(self)
	extra, err = installRunArgs(src, extra, fileExists)
	if err != nil {
		return "", nil, err
	}
	extra = rebase(extra, src, bin)
	if err := install.Bundle(filepath.Dir(self), bin, Version); err != nil {
		return "", nil, fmt.Errorf("copy bundle to %s: %w", bin, err)
	}
	exe = filepath.Join(bin, filepath.Base(self))
	args = []string{"run"}
	if ls := filepath.Join(bin, "llama-server"); fileExists(ls) {
		args = append(args, "--server-bin", ls)
	}
	return exe, append(args, extra...), nil
}

// rebase points a --rpc-bin that installRunArgs found in the running bundle
// at the stable copy instead.
func rebase(args []string, from, to string) []string {
	out := append([]string(nil), args...)
	for i := 0; i+1 < len(out); i++ {
		if out[i] == "--rpc-bin" && filepath.Dir(out[i+1]) == from {
			out[i+1] = filepath.Join(to, filepath.Base(out[i+1]))
		}
	}
	return out
}

func fileExists(p string) bool {
	fi, err := os.Stat(p)
	return err == nil && fi.Mode().IsRegular()
}

// commandLink is where a person's own programs are on Linux: on the PATH of
// most distributions from the next login on.
func commandLink(home string) string {
	return filepath.Join(home, ".local", "bin", "nettrades-node")
}

// linkCommand makes "nettrades-node" a command for this person (#673). A file
// of that name that isn't a link is left alone. The NODE works without it, so
// a failure is said and nothing more.
func linkCommand(home, exe string) {
	link := commandLink(home)
	if fi, err := os.Lstat(link); err == nil {
		if fi.Mode()&os.ModeSymlink == 0 {
			fmt.Println("Note: " + link + " is another program, and was left as it is.")
			return
		}
		_ = os.Remove(link)
	}
	err := os.MkdirAll(filepath.Dir(link), 0o755)
	if err == nil {
		err = os.Symlink(exe, link)
	}
	if err != nil {
		fmt.Println("Note: the command nettrades-node could not be made:", err)
	}
}

// unlinkCommand removes the link that linkCommand made, and no other.
func unlinkCommand(home string) {
	bin, err := install.BinDir(runtime.GOOS, home, os.Getenv("XDG_DATA_HOME"), "")
	if err != nil {
		return
	}
	link := commandLink(home)
	if to, err := os.Readlink(link); err == nil && filepath.Dir(to) == bin {
		_ = os.Remove(link)
	}
}

func removeStableInstall() {
	home, _ := os.UserHomeDir()
	if bin, err := install.BinDir(runtime.GOOS, home, os.Getenv("XDG_DATA_HOME"), ""); err == nil {
		_ = os.RemoveAll(bin) // models and other data are kept
	}
}

func systemdService(cmd string, args []string) error {
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	dir := filepath.Join(home, ".config", "systemd", "user")
	unit := filepath.Join(dir, svcreg.SystemdUnitName)
	// Stop a running copy first: its files are about to be replaced.
	_ = exec.Command("systemctl", "--user", "stop", svcreg.SystemdUnitName).Run()
	if cmd == "uninstall" {
		_ = exec.Command("systemctl", "--user", "disable", svcreg.SystemdUnitName).Run()
		if err := os.Remove(unit); err != nil && !os.IsNotExist(err) {
			return err
		}
		unlinkCommand(home)
		removeStableInstall()
		// The worker's firewall rule (#196) belongs to root; uninstall runs
		// as the user, so it says how to remove the rule instead.
		if _, err := os.Stat(firewallRuleFile); err == nil {
			fmt.Println("The GPU worker's firewall rule is still in place. Remove it with: sudo nettrades-node firewall remove")
		}
		return exec.Command("systemctl", "--user", "daemon-reload").Run()
	}
	exe, runArgs, err := stableInstall(args)
	if err != nil {
		return err
	}
	text, err := svcreg.SystemdUnit(exe, runArgs, hostsafety.MemoryCapBytes(hostsafety.TotalRAM()))
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	if err := os.WriteFile(unit, []byte(text), 0o644); err != nil {
		return err
	}
	for _, a := range [][]string{{"daemon-reload"}, {"enable", svcreg.SystemdUnitName}, {"restart", svcreg.SystemdUnitName}} {
		if out, err := exec.Command("systemctl", append([]string{"--user"}, a...)...).CombinedOutput(); err != nil {
			return fmt.Errorf("systemctl --user %v: %v: %s", a, err, out)
		}
	}
	linkCommand(home, exe)
	fmt.Println("Installed " + exe + " as the systemd user unit " + svcreg.SystemdUnitName + ".")
	if u, err := user.Current(); err == nil && !fileExists("/var/lib/systemd/linger/"+u.Username) {
		fmt.Println("Note: user units stop when you log out. For an always-on Node run: loginctl enable-linger " + u.Username)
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
	_ = exec.Command("launchctl", "bootout", domain+"/"+svcreg.LaunchdLabel).Run() // ignore: may not be loaded
	if cmd == "uninstall" {
		if err := os.Remove(plist); err != nil && !os.IsNotExist(err) {
			return err
		}
		removeStableInstall()
		return nil
	}
	exe, runArgs, err := stableInstall(args)
	if err != nil {
		return err
	}
	logPath := filepath.Join(home, "Library", "Logs", "NETTRADES", "node.log")
	if err := os.MkdirAll(filepath.Dir(logPath), 0o700); err != nil {
		return err
	}
	text, err := svcreg.LaunchdPlist(exe, runArgs, logPath)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(plist), 0o755); err != nil {
		return err
	}
	if err := os.WriteFile(plist, []byte(text), 0o644); err != nil {
		return err
	}
	if out, err := exec.Command("launchctl", "bootstrap", domain, plist).CombinedOutput(); err != nil {
		return fmt.Errorf("launchctl bootstrap: %v: %s", err, out)
	}
	fmt.Println("Installed " + exe + " as the LaunchAgent " + svcreg.LaunchdLabel + ".")
	return nil
}

// wireGuardBackend: the daemon does not manage WireGuard on Linux/macOS yet
// (wgctrl / wireguard-go are a follow-up). The API answers 501.
func wireGuardBackend(func(string, ...any)) api.WireGuard { return nil }
