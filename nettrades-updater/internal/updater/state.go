package updater

import (
	"bufio"
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"time"
)

// Phases in which the installation is not in one piece. After a power cut the
// next start finds the phase and goes back to the version that ran before.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
const (
	phaseNone      = ""
	phaseReplacing = "replacing"  // files and services of the new version
	phaseReturning = "going back" // those of the previous version
)

// State is what the updater remembers between two runs.
type State struct {
	// Installation is a random number that decides this installation's place
	// in a rollout. It is not sent anywhere.
	Installation string `json:"installation"`

	Phase    string   `json:"phase"`
	From     string   `json:"from,omitempty"`
	To       string   `json:"to,omitempty"`
	Backup   string   `json:"backup,omitempty"`
	Services []string `json:"services,omitempty"` // those that ran before
	// Previous is the version that `rollback` goes back to.
	Previous string `json:"previous,omitempty"`

	// Failures counts how often a version was started here and didn't work.
	Failures map[string]int `json:"failures,omitempty"`
	Tried    string         `json:"tried,omitempty"`
	TriedAt  time.Time      `json:"tried_at,omitzero"`

	// Next is a new major version that could be installed, and Approval what
	// an administrator said to it.
	Next     *Next     `json:"next,omitempty"`
	Approval *Approval `json:"approval,omitempty"`

	// What the administration said last (console.go). It counts also while
	// the Coordinator doesn't answer.
	Settings *Settings `json:"settings,omitempty"`
	AskedAt  time.Time `json:"asked_at,omitzero"` // the last wish that was taken up
	Unheard  bool      `json:"unheard,omitempty"` // it didn't answer the last time

	Again      bool      `json:"again,omitempty"` // look at the next run
	StuckAt    time.Time `json:"stuck_at,omitzero"`
	LastCheck  time.Time `json:"last_check,omitzero"`
	Available  string    `json:"available,omitempty"`
	LastResult string    `json:"last_result,omitempty"`
}

// Next describes a new major version for the person who decides about it.
type Next struct {
	Version   string    `json:"version"`
	Published time.Time `json:"published"`
	Changes   []string  `json:"changes,omitempty"`
	Result    string    `json:"result"` // what it waits for
}

// Approval is for one major version. It is over when that is installed.
type Approval struct {
	Major int       `json:"major"` // 0: somebody took it back
	At    time.Time `json:"at"`
	By    string    `json:"by"`
}

func (st *State) approved() int {
	if st.Approval == nil {
		return 0
	}
	return st.Approval.Major
}

// Attempt is one line of the history.
type Attempt struct {
	At      time.Time `json:"at"`
	From    string    `json:"from"`
	To      string    `json:"to"`
	Result  string    `json:"result"`
	Reason  string    `json:"reason,omitempty"`
	Backup  string    `json:"backup,omitempty"`
	Seconds int       `json:"seconds"`
	ByHand  bool      `json:"by_hand"`
}

// Results of an attempt.
const (
	ResultInstalled  = "installed"
	ResultNotStarted = "not started" // nothing was changed
	ResultWentBack   = "went back"   // the previous version runs again
	ResultStuck      = "needs help"  // the previous version doesn't run either
)

type store struct{ dir string }

func (s store) path(parts ...string) string {
	return filepath.Join(append([]string{s.dir}, parts...)...)
}

func (s store) load() (*State, error) {
	raw, err := os.ReadFile(s.path("state.json"))
	if errors.Is(err, fs.ErrNotExist) {
		id := make([]byte, 16)
		if _, err := rand.Read(id); err != nil {
			return nil, err
		}
		return &State{Installation: hex.EncodeToString(id)}, nil
	}
	if err != nil {
		return nil, err
	}
	var st State
	if err := json.Unmarshal(raw, &st); err != nil {
		return nil, fmt.Errorf("%s can't be read: %w", s.path("state.json"), err)
	}
	return &st, nil
}

func (s store) save(st *State) error {
	raw, err := json.MarshalIndent(st, "", "  ")
	if err != nil {
		return err
	}
	return writeAtomic(s.path("state.json"), append(raw, '\n'), 0o600)
}

func (s store) record(a Attempt) error {
	raw, err := json.Marshal(a)
	if err != nil {
		return err
	}
	file, err := os.OpenFile(s.path("history.jsonl"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	_, err = file.Write(append(raw, '\n'))
	if err == nil {
		err = file.Sync()
	}
	if cerr := file.Close(); err == nil {
		err = cerr
	}
	return err
}

// history returns the last n attempts, the newest first. A line that a power
// cut left half written is skipped.
func (s store) history(n int) ([]Attempt, error) {
	raw, err := os.ReadFile(s.path("history.jsonl"))
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var all []Attempt
	for lines := bufio.NewScanner(bytes.NewReader(raw)); lines.Scan(); {
		var a Attempt
		if json.Unmarshal(lines.Bytes(), &a) == nil {
			all = append([]Attempt{a}, all...)
		}
	}
	return all[:min(n, len(all))], nil
}
