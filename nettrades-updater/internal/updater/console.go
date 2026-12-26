package updater

import (
	"context"
	"encoding/json"
	"fmt"
	"slices"
	"strings"
	"time"
)

// The administration screen of the Coordinator (#602). The updater goes to
// it, never the other way round: at each run it hands over a Report and gets
// the Choices of the administrator. The Coordinator can so choose when, and
// whether a new major version may come; it can't name a release, a file or a
// command. What is installed is still only what NETTRADES signed.
//
// While the Coordinator doesn't answer, its last answer counts.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

// Report is what the administration shows.
type Report struct {
	Installed  string    `json:"installed"`
	Installing string    `json:"installing,omitempty"`
	Available  string    `json:"available,omitempty"`
	Result     string    `json:"result,omitempty"`
	CheckedAt  time.Time `json:"checked_at,omitzero"`
	Previous   string    `json:"previous,omitempty"`
	Next       *Next     `json:"next,omitempty"`
	Approval   *Approval `json:"approval,omitempty"`
	Policy     Settings  `json:"policy"`
	Pin        string    `json:"pin,omitempty"`
	Fixed      []string  `json:"fixed"`
	TimeZone   string    `json:"time_zone"`
	History    []Attempt `json:"history"`
}

// Settings are the parts of the policy that the administration may set.
type Settings struct {
	Automatic   *bool   `json:"automatic,omitempty"`
	Channel     *string `json:"channel,omitempty"`
	WindowStart *string `json:"window_start,omitempty"`
	WindowEnd   *string `json:"window_end,omitempty"`
	DeferDays   *int    `json:"defer_days,omitempty"`
}

// Choices are the administration's answer.
type Choices struct {
	Settings *Settings `json:"settings"`
	Approval *Approval `json:"approval"`
	Asked    *Asked    `json:"asked"`
}

// Asked is something an administrator wants now.
type Asked struct {
	What string    `json:"what"` // "check" or "install"
	At   time.Time `json:"at"`
	By   string    `json:"by"`
}

// policy is what counts: the policy file, then the administration, then the
// defaults.
func (u *Updater) policy(st *State) Policy {
	p := u.Policy
	if s := st.Settings; s != nil {
		set(&p.Automatic, s.Automatic, u.Fixed, "automatic")
		set(&p.Channel, s.Channel, u.Fixed, "channel")
		set(&p.WindowStart, s.WindowStart, u.Fixed, "window_start")
		set(&p.WindowEnd, s.WindowEnd, u.Fixed, "window_end")
		set(&p.DeferDays, s.DeferDays, u.Fixed, "defer_days")
	}
	return p
}

func set[T any](to, value *T, fixed []string, name string) {
	if value != nil && !slices.Contains(fixed, name) {
		*to = *value
	}
}

func (u *Updater) report(st *State, installing string) Report {
	_, text, _ := u.current()
	p := u.policy(st)
	zone, _ := u.now().Zone()
	history, _ := u.store.history(10)
	for i := range history {
		history[i].Reason = shorten(history[i].Reason, 500)
	}
	fixed := u.Fixed
	if fixed == nil {
		fixed = []string{}
	}
	if history == nil {
		history = []Attempt{}
	}
	return Report{
		Installed: text, Installing: installing, Available: st.Available, Result: shorten(st.LastResult, 500),
		CheckedAt: st.LastCheck, Previous: st.Previous, Next: st.Next, Approval: st.Approval,
		Policy: Settings{Automatic: &p.Automatic, Channel: &p.Channel, WindowStart: &p.WindowStart, WindowEnd: &p.WindowEnd, DeferDays: &p.DeferDays},
		Pin:    p.Pin, Fixed: fixed, TimeZone: zone, History: history,
	}
}

// console hands the report over and remembers the administrator's choices. It
// returns what they want now, if that is new. Nothing here stops an update:
// security updates must come also when the Coordinator can't be asked.
func (u *Updater) console(ctx context.Context, st *State, installing string) *Asked {
	if ctx.Err() != nil {
		return nil
	}
	raw, err := json.Marshal(u.report(st, installing))
	if err != nil {
		return nil
	}
	answer, err := u.Platform.Console(ctx, raw)
	var c Choices
	if err == nil {
		err = json.Unmarshal(answer, &c)
	}
	if err != nil {
		if !st.Unheard { // once, not every few minutes
			u.say("The administration can't be asked, so its last answer counts: %s", shorten(err.Error(), 500))
			st.Unheard = true
			_ = u.store.save(st)
		}
		return nil
	}
	before, _ := json.Marshal(st)
	st.Unheard = false
	u.settings(st, c.Settings)
	u.decision(st, c.Approval)
	if after, _ := json.Marshal(st); string(after) != string(before) {
		if err := u.store.save(st); err != nil {
			u.say("%s", err)
			return nil
		}
	}
	if a := c.Asked; a != nil && a.At.After(st.AskedAt) && recent(a.At, u.now().Add(time.Minute), 24*time.Hour) {
		return a
	}
	return nil
}

func (u *Updater) settings(st *State, s *Settings) {
	old := st.Settings
	was, _ := json.Marshal(old)
	now, _ := json.Marshal(s)
	if string(was) == string(now) {
		return
	}
	st.Settings = s
	if err := u.policy(st).validate(); err != nil {
		u.say("The settings from the administration don't count: %s", err)
		st.Settings = old
		return
	}
	st.Again = true
}

// decision takes over what an administrator said to a new major version,
// unless somebody decided on this computer later.
func (u *Updater) decision(st *State, a *Approval) {
	if a == nil || st.Approval != nil && !a.At.After(st.Approval.At) {
		return
	}
	version, _, err := u.current()
	if err != nil || a.Major > 0 && a.Major <= version.Major() {
		return // it is installed
	}
	st.Again = true
	if a.Major == 0 {
		u.withdraw(st, *a)
		return
	}
	u.say("Version %d is approved by %s.", a.Major, a.By)
	st.Approval = a
}

// answer does what an administrator asked for. It is remembered first, so
// that a computer that stops in the middle doesn't begin again.
func (u *Updater) answer(ctx context.Context, st *State, asked *Asked) error {
	st.AskedAt = asked.At
	if err := u.store.save(st); err != nil {
		return err
	}
	c, decision, err := u.look(ctx, st)
	u.console(ctx, st, "")
	if err != nil {
		return err
	}
	by := strings.TrimSpace(asked.By)
	switch asked.What {
	case "check":
		u.say("%s asked for a look. Version %s: %s.", by, c.Version, decision.Reason)
		return nil
	case "install":
		version, _, err := u.current()
		if err != nil {
			return err
		}
		if err := Suitable(c.Manifest, version); err != nil {
			u.say("%s asked for an update. Version %s: %s.", by, c.Version, err)
			return nil
		}
		u.say("%s asked for an update now.", by)
		return u.install(ctx, st, c, true)
	}
	return fmt.Errorf("the administration asks for something unknown: %q", asked.What)
}
