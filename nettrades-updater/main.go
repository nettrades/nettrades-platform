// Command nettrades-updater keeps a Coordinator up to date (ADR-041). See
// docs/developer/coordinator-updates.md, and the text of usage below.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"os/user"
	"path/filepath"
	"strconv"
	"syscall"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-updater/internal/updater"
)

// Version is set when the program is built.
var Version = "dev"

const usage = `usage: nettrades-updater COMMAND [options]

  run                      install what is due, in the hours for it (the timer)
  upgrade [--major] [--dry-run] [--from=DIR]
                           install the newest release now; a new major
                           version only when it is approved, or with --major
  approve VERSION          let a new major version be installed, for example 2
  withdraw                 take that back
  rollback                 go back to the version before the last update
  recover                  undo an interrupted update (when the computer starts)
  status [--json]          version, policy and the last attempts
  verify DIR               check the release in a folder
  version                  this program's version

options: --root=DIR (/opt/nettrades)  --state=DIR (/var/lib/nettrades-updater)
         --policy=FILE (/etc/nettrades/updater.json)
`

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	err := run(ctx, os.Args[1:], os.Stdout)
	stop()
	if err != nil {
		fmt.Fprintln(os.Stderr, "nettrades-updater:", err)
		os.Exit(1)
	}
}

func run(ctx context.Context, args []string, out io.Writer) error {
	if len(args) == 0 || args[0] == "help" || args[0] == "--help" || args[0] == "-h" {
		_, err := io.WriteString(out, usage)
		return err
	}
	command := args[0]
	flags := flag.NewFlagSet(command, flag.ContinueOnError)
	flags.SetOutput(io.Discard)
	root := flags.String("root", "/opt/nettrades", "")
	state := flags.String("state", "/var/lib/nettrades-updater", "")
	policyFile := flags.String("policy", "/etc/nettrades/updater.json", "")
	dryRun := flags.Bool("dry-run", false, "")
	from := flags.String("from", "", "")
	asJSON := flags.Bool("json", false, "")
	major := flags.Bool("major", false, "")
	by := flags.String("by", account(), "")
	if err := flags.Parse(args[1:]); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			_, err = io.WriteString(out, usage)
		}
		return err
	}
	if command == "version" {
		_, err := fmt.Fprintln(out, Version)
		return err
	}
	if command == "verify" {
		if flags.NArg() != 1 {
			return errors.New("verify needs the folder of a release")
		}
		return updater.VerifyFolder(ctx, flags.Arg(0), out)
	}
	approve := 0
	if command == "approve" {
		n, err := strconv.Atoi(flags.Arg(0))
		if err != nil || n < 1 {
			return errors.New("approve needs the new major version, for example 2")
		}
		approve = n
		if err := flags.Parse(flags.Args()[1:]); err != nil { // options may follow it
			return err
		}
	}
	if flags.NArg() != 0 {
		return fmt.Errorf("unknown argument %q", flags.Arg(0))
	}
	if (*dryRun || *major) && command != "upgrade" {
		return errors.New("--dry-run and --major belong to upgrade")
	}
	if *from != "" && command != "upgrade" && command != "approve" {
		return errors.New("--from belongs to upgrade and approve")
	}
	policy, err := updater.LoadPolicy(*policyFile)
	if err != nil {
		return err
	}
	fixed, err := updater.FixedBy(*policyFile)
	if err != nil {
		return err
	}
	source, err := updater.NewSource(policy.Feed)
	if err != nil {
		return err
	}
	if *from != "" {
		dir, err := filepath.Abs(*from)
		if err != nil {
			return err
		}
		source = updater.Folder(dir)
	}
	u := updater.New(*root, *state, policy, source, out)
	u.Fixed = fixed
	switch command {
	case "run":
		return u.Run(ctx)
	case "upgrade":
		if *dryRun {
			return u.Plan(ctx, *major)
		}
		return u.Upgrade(ctx, *major)
	case "approve":
		return u.Approve(ctx, approve, *by)
	case "withdraw":
		return u.Withdraw(ctx, *by)
	case "rollback":
		return u.Rollback(ctx, *by)
	case "recover":
		return u.Recover(ctx)
	case "status":
		return status(u, out, *asJSON)
	}
	return fmt.Errorf("unknown command %q; see nettrades-updater help", command)
}

// account is the name of whoever runs this, for the record.
func account() string {
	if name := os.Getenv("SUDO_USER"); name != "" {
		return name
	}
	if who, err := user.Current(); err == nil {
		return who.Username
	}
	return "unknown"
}

func status(u *updater.Updater, out io.Writer, asJSON bool) error {
	s, err := u.Status()
	if err != nil {
		return err
	}
	if asJSON {
		enc := json.NewEncoder(out)
		enc.SetIndent("", "  ")
		return enc.Encode(s)
	}
	line := func(name, value string) {
		if value != "" {
			_, _ = fmt.Fprintf(out, "%-12s %s\n", name, value)
		}
	}
	when := func(t time.Time) string {
		if t.IsZero() {
			return ""
		}
		return t.Local().Format("2006-01-02 15:04")
	}
	how := fmt.Sprintf("automatic, %s channel, between %s and %s", s.Policy.Channel, s.Policy.WindowStart, s.Policy.WindowEnd)
	if !s.Policy.Automatic {
		how = "only when a person starts them"
	}
	if s.Policy.Pin != "" {
		how += ", kept at version " + s.Policy.Pin
	}
	line("Installed", s.Installed)
	line("Newest", s.State.Available)
	line("Last look", when(s.State.LastCheck))
	line("Result", s.State.LastResult)
	line("Updates", how)
	line("Way back", s.State.Previous)
	if n := s.State.Next; n != nil {
		line("New major", fmt.Sprintf("%s of %s: %s", n.Version, n.Published.Local().Format("2006-01-02"), n.Result))
		for _, change := range n.Changes {
			line("", "- "+change)
		}
		if a := s.State.Approval; a != nil && a.Major > 0 {
			line("Approved", fmt.Sprintf("version %d by %s, %s", a.Major, a.By, when(a.At)))
		} else {
			v, _ := updater.ParseVersion(n.Version)
			line("To approve", fmt.Sprintf("scripts/nettrades updates approve %d", v.Major()))
		}
	}
	for _, a := range s.History {
		line(when(a.At), fmt.Sprintf("%s -> %s: %s", a.From, a.To, a.Result))
	}
	return nil
}
