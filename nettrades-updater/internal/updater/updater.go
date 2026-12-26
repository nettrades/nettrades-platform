// Package updater keeps a Coordinator up to date by itself (ADR-041).
//
// It installs only releases that NETTRADES signed, in the hours that the
// organisation chose, and goes back to the version that ran before when the
// new one doesn't pass the health gate:
//
//  1. Check: the signature, the versions, the space on the disk, that the
//     installation is healthy now, every file and every image. All downloads
//     happen here, while the installed version goes on working.
//  2. Backup: scripts/backup.sh.
//  3. Replace: the files, then the services. The new version brings the
//     database up to date before it answers (the infra-migrate service).
//  4. Health gate. If it fails: the previous files and services again. The
//     database stays as it is, because each release's code works with the
//     next release's tables.
//
// Up to and including the backup a failure changes nothing. From there on the
// phase in state.json says what to undo, also after a power cut.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
package updater

import (
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

const (
	versionFile = "VERSION"
	// filesList names every file of a release, one per line, this one too.
	filesList = "RELEASE-FILES"
	// Images are compressed when they are downloaded, and a backup comes on
	// top; the release's own number covers the images only.
	reserveBytes = 5 << 30
	// One try of a version in a night.
	retryAfter = 20 * time.Hour
	// In the window, and with an installation that doesn't start.
	lookPause = 30 * time.Minute
)

// Updater works on one installation.
type Updater struct {
	Root   string // the installation's folder
	Policy Policy // the defaults and the policy file
	// Fixed names what the policy file says. The administration can't change
	// it (console.go).
	Fixed    []string
	Source   Source
	Platform Platform
	Log      io.Writer

	// GateTime is how long a started version has until it is healthy.
	GateTime time.Duration
	// GatePause is the time between two looks.
	GatePause time.Duration

	key   string
	now   func() time.Time
	store store
}

// New returns the updater of the installation in root, which remembers what
// it did in the folder state.
func New(root, state string, policy Policy, source Source, log io.Writer) *Updater {
	return &Updater{
		Root: root, Policy: policy, Source: source, Log: log,
		Platform: Host{Root: root, Log: log},
		GateTime: time.Duration(policy.GateMinutes) * time.Minute, GatePause: 15 * time.Second,
		key: signingPublicKey, now: time.Now, store: store{dir: state},
	}
}

func (u *Updater) say(format string, args ...any) {
	_, _ = fmt.Fprintf(u.Log, format+"\n", args...)
}

// open takes the lock and reads the state. An update that a power cut or a
// stop interrupted is undone first.
func (u *Updater) open(ctx context.Context) (*State, func(), error) {
	if err := checkAccount(u.Root); err != nil {
		return nil, nil, err
	}
	if _, err := os.Lstat(filepath.Join(u.Root, ".git")); err == nil {
		return nil, nil, errors.New("this is a checkout of the source code: update it with git and scripts/nettrades-setup.sh")
	}
	if err := os.MkdirAll(u.store.dir, 0o700); err != nil {
		return nil, nil, err
	}
	release, err := lock(u.store.path("lock"))
	if err != nil {
		return nil, nil, err
	}
	st, err := u.store.load()
	if err == nil && st.Phase != phaseNone {
		u.say("The update to %s was interrupted.", st.To)
		if st.Phase == phaseReplacing {
			u.failed(st, st.To)
		}
		err = u.goBack(ctx, st, Attempt{At: u.now(), From: st.From, To: st.To, Backup: st.Backup}, errors.New("the computer or the updater stopped during the update"))
		if errors.Is(err, errWentBack) {
			err = nil
		}
	}
	if err != nil {
		release()
		return nil, nil, err
	}
	return st, release, nil
}

// Recover undoes an interrupted update. It runs when the computer starts.
func (u *Updater) Recover(ctx context.Context) error {
	_, release, err := u.open(ctx)
	if err != nil {
		return err
	}
	release()
	return nil
}

func (u *Updater) current() (Version, string, error) {
	raw, err := os.ReadFile(filepath.Join(u.Root, versionFile))
	if err != nil {
		return Version{}, "", fmt.Errorf("the installed version is not known: %w", err)
	}
	text := strings.TrimSpace(string(raw))
	v, err := ParseVersion(text)
	return v, text, err
}

// candidate is a release that passed the checks of its description.
type candidate struct {
	*Manifest
	raw, sig []byte
	offer    Offer
}

// choice is what the feed has for this installation.
type choice struct {
	own  *candidate // the newest release of the installed major version
	next *candidate // a newer major version that can follow the installed one
}

// find gets the newest release of the installed major version, and a newer
// major version if there is one. Security updates of the installed version
// must not depend on the other one, so trouble with that is only said.
// Where the organisation chose one version (pin), that is the only one.
func (u *Updater) find(ctx context.Context, policy Policy, current Version) (*choice, error) {
	if policy.Pin != "" {
		c, err := u.candidate(ctx, Offer{Version: policy.Pin, Percent: 100})
		return &choice{own: c}, err
	}
	short, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	offers, err := u.Source.Offers(short, policy.Channel)
	if err != nil {
		return nil, fmt.Errorf("no list of releases: %w", err)
	}
	found := &choice{}
	for _, offer := range offers { // the newest first
		v, _ := ParseVersion(offer.Version)
		switch {
		case v.Major() == current.Major():
			if found.own, err = u.candidate(ctx, offer); err != nil {
				return nil, err
			}
		case v.Major() > current.Major() && found.next == nil:
			c, err := u.candidate(ctx, offer)
			if err == nil {
				err = Suitable(c.Manifest, current)
			}
			if err != nil {
				u.say("Version %s is not for this installation: %s.", offer.Version, err)
				continue
			}
			found.next = c
		}
	}
	if found.own == nil && found.next == nil {
		return nil, fmt.Errorf("the list has no release for version %d", current.Major())
	}
	return found, nil
}

func (u *Updater) candidate(ctx context.Context, offer Offer) (*candidate, error) {
	m, raw, sig, err := fetchManifest(ctx, u.Source, offer.Version, u.key)
	if err != nil {
		return nil, fmt.Errorf("version %s: %w", offer.Version, err)
	}
	return &candidate{Manifest: m, raw: raw, sig: sig, offer: offer}, nil
}

// Run is what the timer calls every few minutes. It asks the administration
// what its administrator chose, looks for a release once a day, and installs
// what is due when the window is open.
func (u *Updater) Run(ctx context.Context) error {
	now := u.now()
	if st, err := u.store.load(); err == nil && st.Phase == phaseReturning && recent(st.StuckAt, now, lookPause) {
		return nil // open would start everything again
	}
	st, release, err := u.open(ctx)
	if err != nil {
		return err
	}
	defer release()
	asked := u.console(ctx, st, "")
	if asked != nil {
		return u.answer(ctx, st, asked)
	}
	policy := u.policy(st)
	open := policy.Open(now, st.Installation)
	pause := 24 * time.Hour
	if open {
		pause = lookPause
	}
	if !st.Again && recent(st.LastCheck, now, pause) {
		return nil
	}
	c, decision, err := u.look(ctx, st)
	u.console(ctx, st, "")
	if err != nil {
		return err
	}
	switch {
	case !decision.Install:
		u.say("Version %s: %s.", c.Version, decision.Reason)
		if st.Next != nil && st.Next.Version != c.Version {
			u.say("Version %s: %s.", st.Next.Version, st.Next.Result)
		}
		return nil
	case !open:
		u.say("Version %s is due. It is installed between %s and %s.", c.Version, policy.WindowStart, policy.WindowEnd)
		return nil
	}
	if st.Tried == c.Version && recent(st.TriedAt, now, retryAfter) {
		u.say("Version %s was tried a short while ago. The next try is in the next night.", c.Version)
		return nil
	}
	return u.install(ctx, st, c, false)
}

// recent reports whether then is less than d ago. A time in the future, after
// the clock was wrong, is not.
func recent(then, now time.Time, d time.Duration) bool {
	return now.Sub(then) < d && !now.Before(then)
}

// look finds what there is, decides about it and remembers both. It returns
// the new major version if that is to be installed, and else the newest
// release of the installed one.
func (u *Updater) look(ctx context.Context, st *State) (*candidate, Decision, error) {
	version, _, err := u.current()
	if err != nil {
		return nil, Decision{}, err
	}
	policy := u.policy(st)
	found, err := u.find(ctx, policy, version)
	st.LastCheck, st.Again = u.now(), false
	if err != nil {
		st.LastResult = err.Error()
		_ = u.store.save(st)
		return nil, Decision{}, err
	}
	decide := func(c *candidate) Decision {
		return policy.Decide(c.Manifest, version, u.now(), st.Installation, c.offer.Percent, st.Failures[c.Version], st.approved())
	}
	c, decision := found.own, Decision{}
	if c != nil {
		decision = decide(c)
	}
	st.Next = nil
	if n := found.next; n != nil {
		about := decide(n)
		st.Next = &Next{Version: n.Version, Published: n.Published, Changes: n.Changes, Result: about.Reason}
		if about.Install || c == nil {
			c, decision = n, about
		}
	}
	st.Available, st.LastResult = c.Version, decision.Reason
	return c, decision, u.store.save(st)
}

// Approve lets a new major version be installed in the next night, as every
// other update. Only one that is there can be approved, so that nobody
// agrees to something that can't be read yet.
func (u *Updater) Approve(ctx context.Context, major int, by string) error {
	st, release, err := u.open(ctx)
	if err != nil {
		return err
	}
	defer release()
	if _, _, err := u.look(ctx, st); err != nil {
		return err
	}
	if st.Next == nil {
		return errors.New("there is no new major version")
	}
	if v, _ := ParseVersion(st.Next.Version); v.Major() != major {
		return fmt.Errorf("the new major version is %d (%s), not %d", v.Major(), st.Next.Version, major)
	}
	st.Approval = &Approval{Major: major, At: u.now(), By: by}
	if _, _, err := u.look(ctx, st); err != nil { // what it means for this night
		return err
	}
	st.Again = true // also when the updater has looked in this night already
	if err := u.store.save(st); err != nil {
		return err
	}
	policy := u.policy(st)
	u.say("Version %d is approved: %s. It is installed between %s and %s, or now with: scripts/nettrades upgrade --major",
		major, st.Next.Version, policy.WindowStart, policy.WindowEnd)
	if !policy.Automatic {
		u.say("Automatic updates are off here, so a person has to start it.")
	}
	return nil
}

// Withdraw takes the approval back. It asks nobody else, so it also works
// without a connection.
func (u *Updater) Withdraw(ctx context.Context, by string) error {
	st, release, err := u.open(ctx)
	if err != nil {
		return err
	}
	defer release()
	if st.approved() == 0 {
		return errors.New("no major version is approved")
	}
	u.say("Version %d is not approved any more.", st.Approval.Major)
	u.withdraw(st, Approval{At: u.now(), By: by})
	return u.store.save(st)
}

// withdraw remembers that somebody took the approval back, and when: an older
// approval from the administration doesn't count any more.
func (u *Updater) withdraw(st *State, decision Approval) {
	decision.Major = 0
	st.Approval = &decision
	if st.Next != nil {
		st.Next.Result = "it is a new major version, which an administrator approves first"
	}
}

// wanted chooses what a person's own upgrade installs: the newest release of
// the installed major version, or the new major version if they said so.
func (u *Updater) wanted(ctx context.Context, st *State, current Version, major bool) (*candidate, error) {
	found, err := u.find(ctx, u.policy(st), current)
	if err != nil {
		return nil, err
	}
	if n := found.next; n != nil {
		if v, _ := ParseVersion(n.Version); major || st.approved() == v.Major() {
			return n, nil
		}
		u.say("Version %s is a new major version, so something may work differently:", n.Version)
		for _, line := range n.Changes {
			u.say("  - %s", line)
		}
		u.say("To install it: scripts/nettrades upgrade --major")
	} else if major {
		return nil, errors.New("there is no new major version")
	}
	return found.own, nil
}

// Upgrade installs the newest release now. A person asked for it, so the
// window, the delay and the rollout don't count; every check does. major
// also allows a new major version.
func (u *Updater) Upgrade(ctx context.Context, major bool) error {
	st, release, err := u.open(ctx)
	if err != nil {
		return err
	}
	defer release()
	version, text, err := u.current()
	if err != nil {
		return err
	}
	c, err := u.wanted(ctx, st, version, major)
	if err != nil || c == nil {
		return err
	}
	if err := Suitable(c.Manifest, version); err != nil {
		u.say("Version %s: %s. Installed: %s.", c.Version, err, text)
		if v, _ := ParseVersion(c.Version); v.Compare(version) == 0 {
			return nil
		}
		return err
	}
	return u.install(ctx, st, c, true)
}

// Plan says what Upgrade would do. It writes nothing, not even its own state.
func (u *Updater) Plan(ctx context.Context, major bool) error {
	version, text, err := u.current()
	if err != nil {
		return err
	}
	st, err := u.store.load()
	if err != nil {
		return err
	}
	c, err := u.wanted(ctx, st, version, major)
	if err != nil {
		return err
	}
	u.say("Installed: %s", text)
	if c == nil {
		u.say("This was a dry run. Nothing was changed.")
		return nil
	}
	u.say("Newest:    %s, published %s, signature correct", c.Version, c.Published.Local().Format("2006-01-02"))
	if err := Suitable(c.Manifest, version); err != nil {
		u.say("Nothing to do: %s.", err)
	} else {
		free, err := u.Platform.FreeBytes(ctx)
		if err != nil {
			return err
		}
		u.say("Space:     %s needed, %s free", gigabytes(c.DiskBytes+reserveBytes), gigabytes(free))
		u.say("An upgrade would now:")
		u.say("  1. run the health gate, download %s and %d images, and check each against the release", c.Bundle.Name, len(c.Images))
		u.say("  2. make a backup")
		u.say("  3. replace the files and services; the Coordinator doesn't answer for a few minutes")
		u.say("  4. run the health gate, and go back to %s if it fails", text)
	}
	u.say("This was a dry run. Nothing was changed.")
	return nil
}

func gigabytes(n int64) string { return fmt.Sprintf("%.1f GB", float64(n)/1e9) }

// install takes a checked release through the four steps.
func (u *Updater) install(ctx context.Context, st *State, c *candidate, byHand bool) error {
	_, from, err := u.current()
	if err != nil {
		return err
	}
	a := Attempt{At: u.now(), From: from, To: c.Version, ByHand: byHand}
	u.say("Updating from %s to %s.", from, c.Version)
	st.Tried, st.TriedAt = c.Version, a.At
	if err := u.store.save(st); err != nil {
		return err
	}
	u.console(ctx, st, c.Version)
	defer func() { u.console(ctx, st, "") }()
	next, err := u.prepare(ctx, c)
	if err == nil {
		a.Backup, err = u.Platform.Backup(ctx)
		if err != nil {
			err = fmt.Errorf("backup: %w", err)
		}
	}
	if err == nil {
		// The copy for the update before this one makes room.
		st.Previous = ""
		err = u.store.save(st)
	}
	if err == nil {
		err = keep(u.Root, next.before, next.files, u.store.path("previous"))
	}
	if err != nil {
		// Not counted as a failure of the version: a full disk or a missing
		// connection says nothing about it.
		return u.finish(st, a, ResultNotStarted, err)
	}

	st.Phase, st.From, st.To, st.Backup, st.Services = phaseReplacing, from, c.Version, a.Backup, next.running
	if err := u.store.save(st); err != nil {
		return err
	}
	err = install(next.tree, next.before, next.files, u.Root)
	if err == nil {
		err = u.Platform.Up(ctx, next.services)
	}
	if err == nil {
		err = u.gate(ctx)
	}
	if err != nil {
		if ctx.Err() != nil {
			// The computer shuts down. The phase is on the disk; the next
			// start goes back.
			return fmt.Errorf("stopped during the update: %w", err)
		}
		u.failed(st, c.Version)
		u.say("Version %s doesn't work here: %s", st.To, err)
		return u.goBack(ctx, st, a, err)
	}
	st.Phase, st.Previous = phaseNone, from
	if v, _ := ParseVersion(c.Version); v.Major() <= st.approved() {
		st.Approval = nil // for this one, and not for a later one
	}
	if st.Next != nil && st.Next.Version == c.Version {
		st.Next = nil
	}
	delete(st.Failures, c.Version)
	err = u.finish(st, a, ResultInstalled, nil)
	u.tidy(ctx, from, c.Version)
	return err
}

// prepared is a release that lies next to the installation, complete.
type prepared struct {
	tree     string
	before   []string // files of the installed version
	files    []string // files of the new version
	running  []string // services of the installed version
	services []string // services of the new version
}

func (u *Updater) prepare(ctx context.Context, c *candidate) (*prepared, error) {
	free, err := u.Platform.FreeBytes(ctx)
	if err != nil {
		return nil, err
	}
	if need := c.DiskBytes + reserveBytes; free < need {
		return nil, fmt.Errorf("the disk has %s free, and the update needs %s", gigabytes(free), gigabytes(need))
	}
	// A gate that fails already can't say anything about the new version.
	if err := u.Platform.Healthy(ctx); err != nil {
		return nil, fmt.Errorf("the installation is not healthy now; repair it first (scripts/nettrades doctor): %w", err)
	}
	dir := u.store.path("releases", c.Version)
	if err := os.RemoveAll(dir); err != nil {
		return nil, err
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return nil, err
	}
	archive := filepath.Join(dir, c.Bundle.Name)
	if err := fetchBundle(ctx, u.Source, c.Manifest, archive); err != nil {
		return nil, fmt.Errorf("%s: %w", c.Bundle.Name, err)
	}
	next := &prepared{tree: filepath.Join(dir, "tree")}
	if next.files, err = unpack(archive, next.tree); err != nil {
		return nil, err
	}
	_ = os.Remove(archive)
	if err := checkTree(next.tree, next.files, c.Version); err != nil {
		return nil, err
	}
	for name, content := range map[string][]byte{ManifestName: c.raw, SignatureName: c.sig} {
		if err := writeAtomic(filepath.Join(dir, name), content, 0o600); err != nil {
			return nil, err
		}
	}
	if next.before, err = readList(u.Root); err != nil {
		return nil, fmt.Errorf("the installed version has no list of its files: %w", err)
	}
	if next.running, err = u.Platform.Services(ctx, u.Root); err != nil {
		return nil, err
	}
	if next.services, err = u.Platform.Services(ctx, next.tree); err != nil {
		return nil, err
	}
	images, err := u.Platform.Images(ctx, next.tree, next.services)
	if err != nil {
		return nil, err
	}
	for _, image := range images {
		if !c.Has(image) && !u.own(image) {
			return nil, fmt.Errorf("the release uses an image that it doesn't name: %s", image)
		}
	}
	for i, image := range images {
		u.say("Image %d of %d: %s", i+1, len(images), image)
		if err := u.Platform.Pull(ctx, image); err != nil {
			return nil, err
		}
	}
	return next, nil
}

// own reports whether the organisation chose this image itself, in .env.
func (u *Updater) own(image string) bool {
	raw, err := os.ReadFile(filepath.Join(u.Root, "deploy", "docker", ".env"))
	if err != nil {
		return false
	}
	for _, line := range strings.Split(string(raw), "\n") {
		name, value, _ := strings.Cut(strings.TrimSpace(line), "=")
		if (name == "LLAMA_CPP_IMAGE" || name == "LLAMA_ASR_IMAGE") && strings.Trim(value, `"'`) == image {
			return true
		}
	}
	return false
}

// checkTree makes sure that the bundle is what its description says.
func checkTree(tree string, files []string, version string) error {
	raw, err := os.ReadFile(filepath.Join(tree, versionFile))
	if err != nil || strings.TrimSpace(string(raw)) != version {
		return fmt.Errorf("the bundle is not version %s", version)
	}
	listed, err := readList(tree)
	if err != nil || !slices.Equal(listed, files) {
		return errors.New("the bundle's list of files is wrong")
	}
	return nil
}

func readList(root string) ([]string, error) {
	raw, err := os.ReadFile(filepath.Join(root, filesList))
	if err != nil {
		return nil, err
	}
	names := strings.Fields(string(raw))
	slices.Sort(names)
	return names, nil
}

// gate waits until the installation is healthy, or the time is over.
func (u *Updater) gate(ctx context.Context) error {
	end := time.Now().Add(u.GateTime)
	for {
		err := u.Platform.Healthy(ctx)
		if err == nil {
			return nil
		}
		if ctx.Err() != nil || !time.Now().Add(u.GatePause).Before(end) {
			return fmt.Errorf("health gate: %w", err)
		}
		select {
		case <-ctx.Done():
			return context.Cause(ctx)
		case <-time.After(u.GatePause):
		}
	}
}

// goBack starts the version that ran before. cause is why.
func (u *Updater) goBack(ctx context.Context, st *State, a Attempt, cause error) error {
	u.say("Going back to %s.", st.From)
	st.Phase = phaseReturning
	if err := u.store.save(st); err != nil {
		return err
	}
	err := putBack(u.store.path("previous"), u.Root)
	if err == nil {
		err = u.Platform.Up(ctx, st.Services)
	}
	if err == nil {
		err = u.gate(ctx)
	}
	if err != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("stopped while going back: %w", err)
		}
		// Restoring the backup would throw away what people did since, so a
		// person decides about that. The phase stays: the next start, or the
		// next run, tries again.
		st.StuckAt = u.now()
		u.say("Version %s doesn't start either. The backup from before the update: %s", st.From, st.Backup)
		return u.finish(st, a, ResultStuck, fmt.Errorf("%w; going back: %w", cause, err))
	}
	st.Phase = phaseNone
	return u.finish(st, a, ResultWentBack, cause)
}

// Rollback goes back to the version before the last update because a person
// wants to. The version it leaves isn't installed again by itself.
func (u *Updater) Rollback(ctx context.Context, by string) error {
	st, release, err := u.open(ctx)
	if err != nil {
		return err
	}
	defer release()
	_, text, err := u.current()
	if err != nil {
		return err
	}
	if st.Previous == "" {
		return errors.New("there is no previous version to go back to")
	}
	running, err := u.Platform.Services(ctx, u.Root)
	if err != nil {
		return err
	}
	a := Attempt{At: u.now(), From: text, To: st.Previous, ByHand: true}
	if a.Backup, err = u.Platform.Backup(ctx); err != nil {
		return u.finish(st, a, ResultNotStarted, fmt.Errorf("backup: %w", err))
	}
	if st.Failures == nil {
		st.Failures = map[string]int{}
	}
	st.Failures[text] = maxFailures
	u.withdraw(st, Approval{At: a.At, By: by}) // what is wanted now is this one
	st.From, st.To, st.Backup, st.Previous = st.Previous, text, a.Backup, ""
	if len(st.Services) == 0 {
		st.Services = running
	}
	if err := u.goBack(ctx, st, a, errors.New("a person asked to go back")); !errors.Is(err, errWentBack) {
		return err
	}
	return nil
}

func (u *Updater) failed(st *State, version string) {
	if st.Failures == nil {
		st.Failures = map[string]int{}
	}
	st.Failures[version]++
}

var errWentBack = errors.New("the previous version runs again")

// finish writes the attempt to the history. cause is nil when it worked.
func (u *Updater) finish(st *State, a Attempt, result string, cause error) error {
	a.Result, a.Seconds = result, int(u.now().Sub(a.At).Seconds())
	if cause != nil {
		a.Reason = shorten(cause.Error(), 2000)
	}
	st.LastResult = result
	if a.Reason != "" {
		st.LastResult += ": " + a.Reason
	}
	err := u.store.save(st)
	if !u.known(a) {
		err = errors.Join(err, u.store.record(a))
	}
	switch result {
	case ResultInstalled:
		u.say("Version %s is installed.", a.To)
		return err
	case ResultNotStarted:
		u.say("The update was not started, and nothing was changed: %s", cause)
	case ResultWentBack:
		u.say("The previous version runs again.")
		return errors.Join(errWentBack, cause, err)
	}
	return errors.Join(cause, err)
}

// known reports whether this is the same trouble as last time: a version that
// still doesn't start is tried again and again, and is one line of history.
func (u *Updater) known(a Attempt) bool {
	last, err := u.store.history(1)
	return err == nil && len(last) == 1 && a.Result == ResultStuck &&
		last[0].Result == ResultStuck && last[0].From == a.From && last[0].To == a.To
}

// tidy removes what only versions older than the previous one needed. A
// failure here costs space and nothing else.
func (u *Updater) tidy(ctx context.Context, previous, installed string) {
	dirs, err := os.ReadDir(u.store.path("releases"))
	if err != nil {
		return
	}
	needed := map[string]bool{}
	old := map[string]bool{}
	for _, dir := range dirs {
		raw, err := os.ReadFile(u.store.path("releases", dir.Name(), ManifestName))
		sig, err2 := os.ReadFile(u.store.path("releases", dir.Name(), SignatureName))
		if err == nil && err2 == nil {
			if m, err := ReadManifest(raw, sig, u.key); err == nil {
				for _, image := range m.Images {
					if dir.Name() == previous || dir.Name() == installed {
						needed[image] = true
					} else {
						old[image] = true
					}
				}
			}
		}
		// The files are in the installation now, and in "previous".
		_ = os.RemoveAll(u.store.path("releases", dir.Name(), "tree"))
		if dir.Name() != previous && dir.Name() != installed {
			_ = os.RemoveAll(u.store.path("releases", dir.Name()))
		}
	}
	for image := range old {
		if !needed[image] {
			_ = u.Platform.RemoveImage(ctx, image)
		}
	}
}

// Status is what `status` shows.
type Status struct {
	Installed string    `json:"installed"`
	State     State     `json:"state"`
	Policy    Policy    `json:"policy"`
	History   []Attempt `json:"history"`
}

// Status reads what the updater knows, without the lock and without the
// network.
func (u *Updater) Status() (Status, error) {
	_, text, err := u.current()
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return Status{}, err
	}
	st, err := u.store.load()
	if err != nil {
		return Status{}, err
	}
	history, err := u.store.history(10)
	return Status{Installed: text, State: *st, Policy: u.policy(st), History: history}, err
}
