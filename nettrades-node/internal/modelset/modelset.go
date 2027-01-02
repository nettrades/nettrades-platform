// =============================================================================
// FILE: nettrades-node/internal/modelset/modelset.go
// PURPOSE:
//
//	What a person can choose for one model on this computer (#296):
//
//	  - the context length: how much of a conversation the model sees at
//	    once. It is also what takes the most memory after the model itself;
//	  - the graphics card: as much of the model as fits, or none of it;
//	  - the temperature, for a question that doesn't name one.
//
//	What isn't chosen stays as the program decides. The choices are kept in
//	the NODE's database and become arguments of llama-server when the model
//	starts (internal/engine), so they count for everybody who uses this
//	model: the Launcher's chat, other programs, and the Coordinator.
//
//	There is no number of layers on purpose. llama.cpp keeps the reserve on
//	the graphics card free only while it may choose the number itself
//	(docs/developer/node-host-safety.md, section 7).
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

// Package modelset keeps the settings of each model.
package modelset

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"strconv"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/admission"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

const (
	// MinContext is the shortest context to choose. A shorter one has no room
	// for a question with a document, and the memory check counts with it.
	MinContext = admission.MinContext
	// MaxContext is the longest for a model that doesn't say its own.
	MaxContext = 1 << 20
	// MaxTemperature: above it a model writes nonsense.
	MaxTemperature = 2.0
	// CardOff keeps the whole model off the graphics card.
	CardOff = "off"
)

// ErrInvalid: a value can't be chosen. Its text says which, and why.
var ErrInvalid = errors.New("this can't be set")

// Settings are the choices for one model. nil and "": not chosen.
type Settings struct {
	ContextLength *int     `json:"context_length"`
	GraphicsCard  string   `json:"graphics_card"`
	Temperature   *float64 `json:"temperature"`
}

// Limits says between which context lengths a person can choose.
type Limits struct {
	Min int `json:"min"`
	Max int `json:"max"`
}

// ContextLimits are the limits of a model whose own context is own (0: it
// doesn't say).
func ContextLimits(own uint64) Limits {
	l := Limits{MinContext, MaxContext}
	if own > 0 && own < MaxContext {
		l.Max = int(own)
	}
	l.Min = min(l.Min, l.Max)
	return l
}

// Check says what is wrong with the choices; nil: nothing.
func (s Settings) Check(l Limits) error {
	if c := s.ContextLength; c != nil && (*c < l.Min || *c > l.Max) {
		return fmt.Errorf("%w: the context length of this model is from %d to %d tokens", ErrInvalid, l.Min, l.Max)
	}
	if s.GraphicsCard != "" && s.GraphicsCard != CardOff {
		return fmt.Errorf("%w: graphics_card is %q, or empty for as much as fits", ErrInvalid, CardOff)
	}
	// Written so that a value that isn't a number is refused too.
	if t := s.Temperature; t != nil && !(*t >= 0 && *t <= MaxTemperature) {
		return fmt.Errorf("%w: the temperature is from 0 to %g", ErrInvalid, MaxTemperature)
	}
	return nil
}

// Args are the arguments for llama-server. They come after the others, and
// the last one counts there.
func (s Settings) Args() []string {
	var args []string
	if s.ContextLength != nil {
		args = append(args, "--ctx-size", strconv.Itoa(*s.ContextLength))
	}
	if s.GraphicsCard == CardOff {
		args = append(args, "--n-gpu-layers", "0")
	}
	if s.Temperature != nil {
		args = append(args, "--temp", strconv.FormatFloat(*s.Temperature, 'f', -1, 64))
	}
	return args
}

// Store keeps them. The zero DB (nil) has no settings, and can't save any.
type Store struct{ DB *store.DB }

// ErrNoStore: the NODE's database couldn't be opened.
var ErrNoStore = errors.New("the NODE's database isn't available, so settings can't be saved")

// Get returns the choices for a model; the zero Settings when there are none.
func (s *Store) Get(ctx context.Context, model string) (Settings, error) {
	var out Settings
	if s == nil || s.DB == nil {
		return out, nil
	}
	var card sql.NullString
	err := s.DB.QueryRowContext(ctx,
		`SELECT context_length, graphics_card, temperature FROM model_settings WHERE model = ?`, model).
		Scan(&out.ContextLength, &card, &out.Temperature)
	if errors.Is(err, sql.ErrNoRows) {
		return Settings{}, nil
	}
	if err != nil {
		return Settings{}, fmt.Errorf("the settings of this model can't be read: %w", err)
	}
	out.GraphicsCard = card.String
	return out, nil
}

// Put replaces the choices for a model. Nothing chosen leaves no row.
func (s *Store) Put(ctx context.Context, model string, v Settings) error {
	if s == nil || s.DB == nil {
		return ErrNoStore
	}
	if v == (Settings{}) {
		return s.Forget(ctx, model)
	}
	card := sql.NullString{String: v.GraphicsCard, Valid: v.GraphicsCard != ""}
	_, err := s.DB.ExecContext(ctx,
		`INSERT INTO model_settings (model, context_length, graphics_card, temperature) VALUES (?, ?, ?, ?)
		 ON CONFLICT (model) DO UPDATE SET context_length = excluded.context_length,
		     graphics_card = excluded.graphics_card, temperature = excluded.temperature`,
		model, v.ContextLength, card, v.Temperature)
	return err
}

// Forget removes the choices for a model, for example when it is deleted.
func (s *Store) Forget(ctx context.Context, model string) error {
	if s == nil || s.DB == nil {
		return nil
	}
	_, err := s.DB.ExecContext(ctx, `DELETE FROM model_settings WHERE model = ?`, model)
	return err
}
