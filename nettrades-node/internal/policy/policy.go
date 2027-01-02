// =============================================================================
// FILE: nettrades-node/internal/policy/policy.go
// PURPOSE:
//   What this NODE may do: the operational mode and the API formats it
//   serves (#184, ADR-045 decision 8).
//
//   Two sources decide it:
//     - the local settings, which the person on this computer changes in
//       the Launcher (settings.json in the data directory);
//     - for an enrolled NODE, the policy its Coordinator sends with each
//       heartbeat answer (coordinator-policy.json, kept so it still applies
//       after a restart without contact).
//
//   "Stricter wins": a format is served only if both allow it, and the mode
//   in force is the stricter of the two. A local setting looser than the
//   Coordinator's is refused (ErrSetByOrganisation). A looser mode from the
//   Coordinator (Hybrid Mode, Cloud) lapses to 100% Sovereign AI after the
//   lapse time without an answer; the formats keep the last policy, so
//   local models carry on serving.
//
//   A NODE that isn't enrolled uses its local settings alone.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package policy

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/admission"
)

// The operational modes, strictest first, as the Coordinator names them:
// 100% Sovereign AI, Hybrid Mode and Cloud.
const (
	ModeSovereign = "sovereign"
	ModeHybrid    = "hybrid"
	ModeCloud     = "cloud"
)

// DefaultLapse is how long a looser mode holds without an answer from the
// Coordinator, unless its policy sets another time.
const DefaultLapse = 15 * time.Minute

// The API formats (request shapes) the NODE can serve from its local models.
const (
	FormatChatCompletions = "chat_completions" // OpenAI Chat Completions
	FormatResponses       = "responses"        // OpenAI Responses
	FormatMessages        = "messages"         // Anthropic Messages
)

// ErrSetByOrganisation: a local setting would be looser than the
// Coordinator's policy.
var ErrSetByOrganisation = errors.New("set by your organisation")

// rank orders the modes: a higher rank is looser.
func rank(m string) int {
	switch m {
	case ModeHybrid:
		return 1
	case ModeCloud:
		return 2
	}
	return 0
}

// KnownMode is m if it is one of the three modes, otherwise sovereign: a
// mode the NODE can't read is never looser than 100% Sovereign AI.
func KnownMode(m string) string {
	switch m {
	case ModeSovereign, ModeHybrid, ModeCloud:
		return m
	}
	return ModeSovereign
}

// Stricter is the stricter of two modes.
func Stricter(a, b string) string {
	a, b = KnownMode(a), KnownMode(b)
	if rank(b) < rank(a) {
		return b
	}
	return a
}

// Formats says which API formats are switched on.
type Formats struct {
	ChatCompletions bool `json:"chat_completions"`
	Responses       bool `json:"responses"`
	Messages        bool `json:"messages"`
}

// DefaultFormats: Chat Completions on, as before #184; the administrator
// chooses for Responses and Messages.
func DefaultFormats() Formats { return Formats{ChatCompletions: true} }

// And is the formats both allow.
func (f Formats) And(g Formats) Formats {
	return Formats{
		ChatCompletions: f.ChatCompletions && g.ChatCompletions,
		Responses:       f.Responses && g.Responses,
		Messages:        f.Messages && g.Messages,
	}
}

// Allows reports whether the named format is on.
func (f Formats) Allows(name string) bool {
	switch name {
	case FormatChatCompletions:
		return f.ChatCompletions
	case FormatResponses:
		return f.Responses
	case FormatMessages:
		return f.Messages
	}
	return false
}

// onBeyond lists the formats on in f but off in limit.
func (f Formats) onBeyond(limit Formats) []string {
	var out []string
	if f.ChatCompletions && !limit.ChatCompletions {
		out = append(out, FormatChatCompletions)
	}
	if f.Responses && !limit.Responses {
		out = append(out, FormatResponses)
	}
	if f.Messages && !limit.Messages {
		out = append(out, FormatMessages)
	}
	return out
}

// FormatForPath is the API format a request path belongs to, or "" when the
// path isn't one of the inference formats.
func FormatForPath(p string) string {
	switch p {
	case "/v1/chat/completions":
		return FormatChatCompletions
	case "/v1/responses":
		return FormatResponses
	case "/v1/messages", "/v1/messages/count_tokens":
		return FormatMessages
	}
	return ""
}

// Settings are the local settings. Each is optional: unset ("" or null)
// means no local limit, so an enrolled NODE follows its Coordinator and a
// NODE on its own uses the defaults (100% Sovereign AI, Chat Completions
// only). A value set here can only make an enrolled NODE stricter.
type Settings struct {
	Mode    string   `json:"operational_mode,omitempty"`
	Formats *Formats `json:"api_formats,omitempty"`
	// MemoryCheck is the check before a model loads (#102, internal/
	// admission): strict, balanced or off; unset means balanced on a NODE
	// on its own, and the Coordinator's choice on an enrolled one.
	MemoryCheck string `json:"memory_check,omitempty"`
	// ChatDeleteDays: saved chats are deleted so many days after their last
	// message; 0 or unset: never (#644, chats.go).
	ChatDeleteDays *int `json:"chat_delete_days,omitempty"`
	// UnloadAfterMinutes: a model that had no request for so long gives its
	// memory back; 0: never, unset: DefaultUnloadMinutes (#173, unload.go).
	UnloadAfterMinutes *int `json:"unload_after_minutes,omitempty"`
	// TemperatureLimit of the graphics card in °C (#173). nil: the default.
	TemperatureLimit *int `json:"temperature_limit,omitempty"`
	// AwayAfterMinutes without keyboard and mouse nobody is at the computer
	// (#173). nil: the default.
	AwayAfterMinutes *int `json:"away_after_minutes,omitempty"`
	// StayAwake: the computer doesn't go to sleep while the NODE works
	// (internal/awake); unset: yes (#173).
	StayAwake *bool `json:"stay_awake,omitempty"`
	// AnswerOthers: this computer answers questions of other people in the
	// organisation, when an administrator lets it; unset: yes (#611).
	AnswerOthers *bool `json:"answer_others,omitempty"`
	// PausedUntil: a time (RFC 3339) or UntilResumed; "": not paused (pause.go).
	PausedUntil string `json:"paused_until,omitempty"`
}

// DefaultSettings: no local limits.
func DefaultSettings() Settings { return Settings{} }

// Validate refuses a mode that isn't one of the three (or unset).
func (s Settings) Validate() error {
	if s.Mode != "" && KnownMode(s.Mode) != s.Mode {
		return fmt.Errorf("unknown operational mode %q (use sovereign, hybrid or cloud)", s.Mode)
	}
	if s.MemoryCheck != "" && admission.Known(s.MemoryCheck) == "" {
		return fmt.Errorf("unknown memory check %q (use strict, balanced or off)", s.MemoryCheck)
	}
	if err := checkTemperature(s.TemperatureLimit); err != nil {
		return err
	}
	if err := checkAway(s.AwayAfterMinutes); err != nil {
		return err
	}
	if err := checkUnload(s.UnloadAfterMinutes); err != nil {
		return err
	}
	if err := checkPause(s.PausedUntil); err != nil {
		return err
	}
	return checkChatDays(s.ChatDeleteDays)
}

// memoryCheck is the setting in force: the stricter of the local one and
// the Coordinator's (unset loses to either), balanced when neither is set.
func memoryCheck(local, org string) string {
	if m := admission.Stricter(local, org); m != "" {
		return m
	}
	return admission.Balanced
}

// standalone is what a NODE on its own uses: its settings, or the defaults.
func (s Settings) standalone() (string, Formats) {
	mode, f := ModeSovereign, DefaultFormats()
	if s.Mode != "" {
		mode = KnownMode(s.Mode)
	}
	if s.Formats != nil {
		f = *s.Formats
	}
	return mode, f
}

// Model sources (#310, ADR-048 decision 5): where the NODE may get models.
// SourceInternet allows Hugging Face search and the NETTRADES catalogue;
// SourceCatalogue the catalogue only; SourceCache the Coordinator's model
// cache only, so nothing comes from the internet.
const (
	SourceInternet  = "internet"
	SourceCatalogue = "catalogue"
	SourceCache     = "cache"
)

// sourceRank orders the sources from strictest (0) to loosest.
func sourceRank(s string) int {
	switch s {
	case SourceInternet:
		return 2
	case SourceCatalogue:
		return 1
	}
	return 0
}

// KnownSource is s if it is one of the three sources, otherwise cache: a
// source the NODE can't read never allows more than the cache.
func KnownSource(s string) string {
	switch s {
	case SourceInternet, SourceCatalogue:
		return s
	}
	return SourceCache
}

// SourceAllows reports whether the source in force allows getting a model
// from want (SourceInternet for a search or an address the person typed,
// SourceCatalogue for a catalogue entry).
func SourceAllows(inForce, want string) bool {
	return sourceRank(KnownSource(want)) <= sourceRank(KnownSource(inForce)) &&
		KnownSource(inForce) != SourceCache
}

// Org is the Coordinator's policy, as last received.
type Org struct {
	Mode    string  `json:"operational_mode"`
	Formats Formats `json:"api_formats"`
	// ModelSource is where the NODE may get models (#310). Empty or
	// unknown means cache (KnownSource).
	ModelSource string `json:"model_source,omitempty"`
	// MemoryCheck is the organisation's memory check for its NODEs (#102);
	// empty: the NODE's own setting applies.
	MemoryCheck string `json:"memory_check,omitempty"`
	// Chats is the rule for the chats saved on the NODEs (#644); nil: not
	// known (KnownChats).
	Chats *ChatRule `json:"chats,omitempty"`
	// OwnModels is the rule for the models that people run on the NODEs
	// (#616); nil: the policy is from before there was one, so any model.
	OwnModels *OwnModels `json:"own_models,omitempty"`
	// AgentTools: people may let the assistant look into folders of their
	// computer (#645). Not said is no.
	AgentTools bool `json:"agent_tools,omitempty"`
	// AgentChanges: the assistant may also change files there, after asking
	// the person each time. Not said is no.
	AgentChanges bool `json:"agent_changes,omitempty"`
	// AgentServers are the programs with tools that people may add for the
	// assistant (#646): just these commands. Not said is none.
	AgentServers []AgentServer `json:"agent_servers,omitempty"`
	// Updates is the rule for NETTRADES's own updates on this computer
	// (#321); nil: the Coordinator has none.
	Updates *UpdateRule `json:"updates,omitempty"`
	// LapseSeconds is the Coordinator's lapse time; 0 means DefaultLapse.
	LapseSeconds int       `json:"mode_lapse_seconds,omitempty"`
	ReceivedAt   time.Time `json:"received_at"`
}

// strictest is the policy used when the stored one can't be read: 100%
// Sovereign AI, every format off and models from the cache only, until the
// Coordinator's next answer.
func strictest() *Org {
	return &Org{Mode: ModeSovereign, ModelSource: SourceCache, OwnModels: &OwnModels{Choice: ownModelsUnknown}, Updates: &UpdateRule{}}
}

// beforeFirstAnswer is the ceiling of an enrolled NODE that hasn't had an
// answer yet: 100% Sovereign AI, the default formats, and models from the
// cache only, so a NODE at a site without internet access never downloads
// in the seconds before its Coordinator first answers.
func beforeFirstAnswer() *Org {
	return &Org{Mode: ModeSovereign, Formats: DefaultFormats(), ModelSource: SourceCache, OwnModels: &OwnModels{Choice: ownModelsUnknown}, Updates: &UpdateRule{}}
}

func (o Org) lapse() time.Duration {
	if o.LapseSeconds > 0 {
		return time.Duration(o.LapseSeconds) * time.Second
	}
	return DefaultLapse
}

// ModeAt is the Coordinator's mode at now, and whether a looser mode has
// lapsed to sovereign.
func (o Org) ModeAt(now time.Time) (string, bool) {
	m := KnownMode(o.Mode)
	if m != ModeSovereign && now.Sub(o.ReceivedAt) > o.lapse() {
		return ModeSovereign, true
	}
	return m, false
}

// OrgView is the Coordinator's policy as the Launcher shows it, greyed out
// with "Set by your organisation".
type OrgView struct {
	Mode        string    `json:"operational_mode"`
	Formats     Formats   `json:"api_formats"`
	ModelSource string    `json:"model_source"`
	MemoryCheck string    `json:"memory_check,omitempty"`
	Chats       ChatRule  `json:"chats"`
	OwnModels   OwnModels `json:"own_models"`
	// Updates is nil when the Coordinator has no rule for them.
	Updates    *UpdateRule `json:"updates,omitempty"`
	ReceivedAt time.Time   `json:"received_at,omitzero"`
}

// Effective is what is in force.
type Effective struct {
	Mode    string  `json:"operational_mode"`
	Formats Formats `json:"api_formats"`
	// ModelSource is where models may come from (#310): internet on a NODE
	// on its own, the Coordinator's choice on an enrolled one.
	ModelSource string `json:"model_source"`
	// MemoryCheck is the memory check in force (#102).
	MemoryCheck string `json:"memory_check"`
	// UnloadAfterMinutes without a request, the model that runs gives its
	// memory back; 0: never (#173).
	UnloadAfterMinutes int `json:"unload_after_minutes"`
	// TemperatureLimit: above so many °C of the graphics card there are no new
	// answers (#173).
	TemperatureLimit int `json:"temperature_limit"`
	// AwayAfterMinutes: after so many minutes without keyboard and mouse the
	// computer may answer several people at the same time (#173).
	AwayAfterMinutes int `json:"away_after_minutes"`
	// StayAwake: the computer doesn't go to sleep while the NODE works (#173).
	StayAwake bool `json:"stay_awake"`
	// AnswerOthers: the person has nothing against answering other people
	// (#611). Whether an administrator lets this computer is in /health.
	AnswerOthers bool `json:"answer_others"`
	// PausedUntil is the end of the pause that counts now, or "" (#173).
	PausedUntil string `json:"paused_until"`
	// Chats is what counts for the saved chats (#644).
	Chats Chats `json:"chats"`
	// OwnModels is which models may run here (#616).
	OwnModels OwnModels `json:"own_models"`
	// AgentTools: the assistant may look into the folders that the person
	// chose (#645). An organisation has to allow it.
	AgentTools bool `json:"agent_tools"`
	// AgentChanges: and change files there, after asking each time.
	AgentChanges bool `json:"agent_changes"`
	// AgentServers are the programs with tools that there may be (#646); nil:
	// any, which only a NODE without an organisation has.
	AgentServers []AgentServer `json:"agent_servers"`
	ModeLapsed   bool          `json:"mode_lapsed"`
	Enrolled     bool          `json:"enrolled"`
	// Local is the person's own settings; Organisation the Coordinator's
	// ceiling (nil when not enrolled).
	Local        Settings `json:"local"`
	Organisation *OrgView `json:"organisation,omitempty"`
}

// AgentServer is a program that the organisation allows: the command and its
// arguments, just as they have to be on the NODE.
type AgentServer struct {
	Command string   `json:"command"`
	Args    []string `json:"args"`
}

// ServerAllowed says whether a program with tools may be used.
func (e Effective) ServerAllowed(command string, args []string) bool {
	return e.AgentServers == nil || slices.ContainsFunc(e.AgentServers, func(a AgentServer) bool {
		return a.Command == command && slices.Equal(a.Args, args)
	})
}

// ceiling is the Coordinator's limit for an enrolled NODE.
func ceiling(org *Org) *Org {
	if org == nil {
		return beforeFirstAnswer()
	}
	return org
}

// Combine applies "stricter wins".
func Combine(local Settings, enrolled bool, org *Org, now time.Time) Effective {
	if !enrolled {
		mode, f := local.standalone()
		return Effective{Mode: mode, Formats: f, ModelSource: SourceInternet, MemoryCheck: memoryCheck(local.MemoryCheck, ""),
			UnloadAfterMinutes: unloadAfter(local), TemperatureLimit: temperatureLimit(local), AwayAfterMinutes: awayAfter(local), StayAwake: stayAwake(local), AnswerOthers: answerOthers(local), PausedUntil: pausedUntil(local, now), Chats: chatsInForce(local, nil), OwnModels: AnyModel(), AgentTools: true, AgentChanges: true, Local: local}
	}
	c := ceiling(org)
	m, lapsed := c.ModeAt(now)
	mode, f := m, c.Formats
	if local.Mode != "" {
		mode = Stricter(local.Mode, m)
	}
	if local.Formats != nil {
		f = local.Formats.And(c.Formats)
	}
	src := KnownSource(c.ModelSource)
	chats := KnownChats(c.Chats)
	own := AnyModel()
	if c.OwnModels != nil {
		own = KnownOwnModels(c.OwnModels)
	}
	return Effective{
		Mode:               mode,
		Formats:            f,
		ModelSource:        src,
		MemoryCheck:        memoryCheck(local.MemoryCheck, c.MemoryCheck),
		UnloadAfterMinutes: unloadAfter(local),
		TemperatureLimit:   temperatureLimit(local),
		AwayAfterMinutes:   awayAfter(local),
		StayAwake:          stayAwake(local),
		AnswerOthers:       answerOthers(local),
		PausedUntil:        pausedUntil(local, now),
		Chats:              chatsInForce(local, &chats),
		OwnModels:          own,
		AgentTools:         c.AgentTools,
		AgentChanges:       c.AgentTools && c.AgentChanges,
		AgentServers:       append([]AgentServer{}, c.AgentServers...),
		ModeLapsed:         lapsed,
		Enrolled:           true,
		Local:              local,
		Organisation: &OrgView{
			Mode: m, Formats: c.Formats, ModelSource: src,
			MemoryCheck: admission.Known(c.MemoryCheck), Chats: chats, OwnModels: own, Updates: c.Updates, ReceivedAt: c.ReceivedAt,
		},
	}
}

// CheckLocal refuses a local setting looser than the Coordinator's policy.
// The mode is checked against the Coordinator's mode as sent, not a lapsed
// one: losing contact doesn't make the limit stricter for the settings the
// person may choose, only for what is in force.
func CheckLocal(next Settings, enrolled bool, org *Org, now time.Time) error {
	if err := next.Validate(); err != nil {
		return err
	}
	if !enrolled {
		return nil
	}
	c := ceiling(org)
	if next.Mode != "" && rank(next.Mode) > rank(KnownMode(c.Mode)) {
		return fmt.Errorf("the operational mode is %w (the Coordinator allows at most %q)", ErrSetByOrganisation, KnownMode(c.Mode))
	}
	if err := memoryCheckAllowed(next.MemoryCheck, c.MemoryCheck); err != nil {
		return err
	}
	if err := chatDaysAllowed(next.ChatDeleteDays, c); err != nil {
		return err
	}
	if next.Formats == nil {
		return nil
	}
	if on := next.Formats.onBeyond(c.Formats); len(on) > 0 {
		return fmt.Errorf("API formats %s are switched off: %w", strings.Join(on, ", "), ErrSetByOrganisation)
	}
	return nil
}

// memoryCheckAllowed refuses a local memory check looser than the
// Coordinator's.
func memoryCheckAllowed(local, org string) error {
	if local != "" && admission.Known(org) != "" && admission.Looser(local, org) {
		return fmt.Errorf("the memory check is %w (the Coordinator requires at least %q)", ErrSetByOrganisation, admission.Known(org))
	}
	return nil
}

// Patch is a change to the local settings, in the form of a JSON Merge
// Patch (RFC 7396), which is what PUT /v1/policy takes:
//
//   - a field left out keeps its value;
//   - "operational_mode": a mode sets it, and null or "" removes the local
//     limit (an enrolled NODE then follows its Coordinator, a NODE on its
//     own uses 100% Sovereign AI);
//   - "api_formats": an object changes only the formats it names, each to
//     true or false; null removes the local limit for every format;
//   - "memory_check": strict, balanced or off; null or "" removes the
//     local choice (#102);
//   - "chat_delete_days": days until a saved chat is deleted, 0 or null for
//     never (#644);
//   - "unload_after_minutes": minutes without a request until the model
//     that runs is stopped, 0 for never, null for the default (#173);
//   - "temperature_limit": °C of the graphics card above which there are no
//     new answers, 60 to 85, null for the default, 85 (#173);
//   - "away_after_minutes": minutes without keyboard and mouse until nobody is
//     at the computer, 5 to 120, null for the default, 15 (#173);
//   - "stay_awake": whether the computer stays awake while the NODE works,
//     true or false; null for the default, true (#173);
//   - "answer_others": whether this computer answers questions of other people
//     in the organisation when an administrator lets it, true or false; null
//     for the default, true (#611);
//   - "paused_until": a time, or "resumed" for a pause without an end; null
//     ends the pause (#173).
//
// Any other field, or a value of the wrong type, is refused.
type Patch struct {
	modeSet    bool
	mode       string
	formatsSet bool // api_formats was given: as an object or as null
	formatsNil bool // api_formats was null
	formats    map[string]bool
	memSet     bool
	mem        string
	chatSet    bool
	chatDays   *int
	unloadSet  bool
	unload     *int
	tempSet    bool
	temp       *int
	awaySet    bool
	away       *int
	awakeSet   bool
	awake      *bool
	othersSet  bool
	others     *bool
	pauseSet   bool
	pause      string
}

// formatKeys are the JSON names of the formats, as in Formats.
var formatKeys = []string{FormatChatCompletions, FormatResponses, FormatMessages}

// UnmarshalJSON reads a patch, refusing unknown fields and wrong types.
// encoding/json's DisallowUnknownFields doesn't reach a type with its own
// UnmarshalJSON, so the fields are checked here.
func (p *Patch) UnmarshalJSON(b []byte) error {
	var top map[string]json.RawMessage
	if err := json.Unmarshal(b, &top); err != nil || top == nil {
		return errors.New("the body must be a JSON object")
	}
	*p = Patch{}
	for k, v := range top {
		switch k {
		case "operational_mode":
			p.modeSet = true
			if isNull(v) {
				continue
			}
			if err := json.Unmarshal(v, &p.mode); err != nil {
				return errors.New("operational_mode must be a string or null")
			}
		case "api_formats":
			p.formatsSet = true
			if isNull(v) {
				p.formatsNil = true
				continue
			}
			var f map[string]json.RawMessage
			if err := json.Unmarshal(v, &f); err != nil || f == nil {
				return errors.New("api_formats must be an object or null")
			}
			p.formats = make(map[string]bool, len(f))
			for name, raw := range f {
				if !knownFormat(name) {
					return fmt.Errorf("unknown API format %q", name)
				}
				var on bool
				if isNull(raw) || json.Unmarshal(raw, &on) != nil {
					return fmt.Errorf("api_formats.%s must be true or false", name)
				}
				p.formats[name] = on
			}
		case "memory_check":
			p.memSet = true
			if isNull(v) {
				continue
			}
			if err := json.Unmarshal(v, &p.mem); err != nil {
				return errors.New("memory_check must be a string or null")
			}
			if p.mem != "" && admission.Known(p.mem) == "" {
				return fmt.Errorf("unknown memory check %q (use strict, balanced or off)", p.mem)
			}
		case "chat_delete_days":
			p.chatSet = true
			if isNull(v) {
				continue
			}
			var days int
			if err := json.Unmarshal(v, &days); err != nil {
				return errors.New("chat_delete_days must be a whole number or null")
			}
			if err := checkChatDays(&days); err != nil {
				return err
			}
			p.chatDays = &days
		case "unload_after_minutes":
			p.unloadSet = true
			if isNull(v) {
				continue
			}
			var minutes int
			if err := json.Unmarshal(v, &minutes); err != nil {
				return errors.New("unload_after_minutes must be a whole number or null")
			}
			if err := checkUnload(&minutes); err != nil {
				return err
			}
			p.unload = &minutes
		case "temperature_limit":
			p.tempSet = true
			if isNull(v) {
				continue
			}
			var degrees int
			if err := json.Unmarshal(v, &degrees); err != nil {
				return errors.New("temperature_limit must be a whole number or null")
			}
			if err := checkTemperature(&degrees); err != nil {
				return err
			}
			p.temp = &degrees
		case "away_after_minutes":
			p.awaySet = true
			if isNull(v) {
				continue
			}
			var minutes int
			if err := json.Unmarshal(v, &minutes); err != nil {
				return errors.New("away_after_minutes must be a whole number or null")
			}
			if err := checkAway(&minutes); err != nil {
				return err
			}
			p.away = &minutes
		case "stay_awake":
			p.awakeSet = true
			if isNull(v) {
				continue
			}
			var stay bool
			if err := json.Unmarshal(v, &stay); err != nil {
				return errors.New("stay_awake must be true, false or null")
			}
			p.awake = &stay
		case "answer_others":
			p.othersSet = true
			if isNull(v) {
				continue
			}
			var answer bool
			if err := json.Unmarshal(v, &answer); err != nil {
				return errors.New("answer_others must be true, false or null")
			}
			p.others = &answer
		case "paused_until":
			p.pauseSet = true
			if isNull(v) {
				continue
			}
			if err := json.Unmarshal(v, &p.pause); err != nil {
				return errors.New("paused_until must be a string or null")
			}
			if err := checkPause(p.pause); err != nil {
				return err
			}
		default:
			return fmt.Errorf("unknown field %q", k)
		}
	}
	if p.modeSet && p.mode != "" && KnownMode(p.mode) != p.mode {
		return fmt.Errorf("unknown operational mode %q (use sovereign, hybrid or cloud)", p.mode)
	}
	return nil
}

func isNull(v json.RawMessage) bool { return string(bytes.TrimSpace(v)) == "null" }

func knownFormat(name string) bool {
	for _, k := range formatKeys {
		if k == name {
			return true
		}
	}
	return false
}

// set switches one named format on or off.
func (f *Formats) set(name string, on bool) {
	switch name {
	case FormatChatCompletions:
		f.ChatCompletions = on
	case FormatResponses:
		f.Responses = on
	case FormatMessages:
		f.Messages = on
	}
}

// apply is base with the patch applied. Formats with no local limit yet
// start from what "no local limit" means: the defaults on a NODE on its
// own, every format on (the Coordinator decides) on an enrolled NODE.
func (p Patch) apply(base Settings, enrolled bool) Settings {
	next := base
	if base.Formats != nil {
		f := *base.Formats
		next.Formats = &f
	}
	if p.modeSet {
		next.Mode = p.mode
	}
	if p.memSet {
		next.MemoryCheck = p.mem
	}
	if p.chatSet {
		next.ChatDeleteDays = p.chatDays
	}
	if p.unloadSet {
		next.UnloadAfterMinutes = p.unload
	}
	if p.tempSet {
		next.TemperatureLimit = p.temp
	}
	if p.awaySet {
		next.AwayAfterMinutes = p.away
	}
	if p.awakeSet {
		next.StayAwake = p.awake
	}
	if p.othersSet {
		next.AnswerOthers = p.others
	}
	if p.pauseSet {
		next.PausedUntil = p.pause
	}
	switch {
	case p.formatsNil:
		next.Formats = nil
	case p.formatsSet && len(p.formats) > 0:
		f := DefaultFormats()
		if enrolled {
			f = Formats{ChatCompletions: true, Responses: true, Messages: true}
		}
		if next.Formats != nil {
			f = *next.Formats
		}
		for name, on := range p.formats {
			f.set(name, on)
		}
		next.Formats = &f
	}
	return next
}

// check refuses a patch that loosens a setting the Coordinator set: a mode
// looser than the Coordinator's, or a format it switched off being switched
// on. Only what the patch names is checked, so a setting the Coordinator
// tightened later doesn't stop the person changing another one.
func (p Patch) check(enrolled bool, org *Org) error {
	if !enrolled {
		return nil
	}
	c := ceiling(org)
	if p.modeSet && p.mode != "" && rank(p.mode) > rank(KnownMode(c.Mode)) {
		return fmt.Errorf("the operational mode is %w (the Coordinator allows at most %q)", ErrSetByOrganisation, KnownMode(c.Mode))
	}
	if p.memSet {
		if err := memoryCheckAllowed(p.mem, c.MemoryCheck); err != nil {
			return err
		}
	}
	if err := chatDaysAllowed(p.chatDays, c); err != nil {
		return err
	}
	var on []string
	for _, name := range formatKeys {
		if p.formats[name] && !c.Formats.Allows(name) {
			on = append(on, name)
		}
	}
	if len(on) > 0 {
		return fmt.Errorf("API formats %s are switched off: %w", strings.Join(on, ", "), ErrSetByOrganisation)
	}
	return nil
}

// File names in the data directory.
const (
	settingsFile = "settings.json"
	orgFile      = "coordinator-policy.json"
)

// Store keeps the local settings and the Coordinator's last policy, in
// memory and on disk.
type Store struct {
	dir      string
	enrolled bool

	mu       sync.Mutex
	settings Settings
	org      *Org
}

// Open reads both files from dir. A local settings file that is missing or
// can't be read gives the defaults (the Coordinator's limit still applies).
// A Coordinator policy that exists but can't be read gives the strictest
// policy until the next answer.
func Open(dir string, enrolled bool) (*Store, error) {
	s := &Store{dir: dir, enrolled: enrolled, settings: DefaultSettings()}
	if b, err := os.ReadFile(filepath.Join(dir, settingsFile)); err == nil {
		var v Settings
		if json.Unmarshal(b, &v) == nil && v.Validate() == nil {
			s.settings = v
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	if b, err := os.ReadFile(filepath.Join(dir, orgFile)); err == nil {
		var v Org
		if json.Unmarshal(b, &v) == nil {
			v.Mode = KnownMode(v.Mode)
			s.org = &v
		} else {
			s.org = strictest()
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	return s, nil
}

// Enrolled reports whether the store applies a Coordinator's policy.
func (s *Store) Enrolled() bool { return s.enrolled }

// Settings returns the local settings.
func (s *Store) Settings() Settings {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.settings
}

// SetSettings checks and saves new local settings.
func (s *Store) SetSettings(next Settings, now time.Time) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := CheckLocal(next, s.enrolled, s.org, now); err != nil {
		return err
	}
	b, err := json.MarshalIndent(next, "", "  ")
	if err != nil {
		return err
	}
	if err := writeAtomic(filepath.Join(s.dir, settingsFile), b); err != nil {
		return err
	}
	s.settings = next
	return nil
}

// Apply checks a patch against the Coordinator's policy, then merges it
// into the local settings and saves them, all under one lock so two
// changes at once can't lose each other. A refused patch changes nothing.
func (s *Store) Apply(p Patch) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := p.check(s.enrolled, s.org); err != nil {
		return err
	}
	next := p.apply(s.settings, s.enrolled)
	if err := next.Validate(); err != nil {
		return err
	}
	b, err := json.MarshalIndent(next, "", "  ")
	if err != nil {
		return err
	}
	if err := writeAtomic(filepath.Join(s.dir, settingsFile), b); err != nil {
		return err
	}
	s.settings = next
	return nil
}

// SetOrg records the Coordinator's policy from a heartbeat answer. It
// applies from the next request at once; saving it is best effort, and a
// failure is returned for the log.
func (s *Store) SetOrg(o Org) error {
	o.Mode = KnownMode(o.Mode)
	s.mu.Lock()
	s.org = &o
	s.mu.Unlock()
	b, err := json.MarshalIndent(o, "", "  ")
	if err != nil {
		return err
	}
	return writeAtomic(filepath.Join(s.dir, orgFile), b)
}

// Effective is what is in force at now.
func (s *Store) Effective(now time.Time) Effective {
	s.mu.Lock()
	defer s.mu.Unlock()
	return Combine(s.settings, s.enrolled, s.org, now)
}

// writeAtomic writes a file readable only by this account: a temporary
// file in the same folder, synced, then renamed over the old one.
func writeAtomic(path string, b []byte) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, ".policy-*.tmp")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name()) // no-op after a successful rename
	if err := tmp.Chmod(0o600); err != nil && runtime.GOOS != "windows" {
		tmp.Close()
		return err
	}
	if _, err := tmp.Write(b); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}
