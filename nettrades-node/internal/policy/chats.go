// =============================================================================
// FILE: nettrades-node/internal/policy/chats.go
// PURPOSE:
//
//	How long the chats saved on this computer are kept, and whether a person
//	may delete them (#644).
//
//	On a NODE alone the person decides. On a NODE of an organisation its rule
//	counts, for chats that began while the computer belonged to it. It is the
//	same rule as on the Coordinator (src/core/conversation_rules.py), and it
//	counts without a connection too. Chats from before that, or from another
//	organisation, stay the person's own.
//
//	A rule that isn't known deletes nothing: a chat can leave the list, and
//	goes for good when the rule is known and allows it.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package policy

import "fmt"

// Who may delete, as the Coordinator names it.
const (
	PeopleDeleteYes  = "yes"  // what a person deletes is removed once KeepDays allows it
	PeopleDeleteList = "list" // it leaves the person's list; the organisation keeps it
	PeopleDeleteNo   = "no"
)

// MaxChatDays is the longest time a person can choose.
const MaxChatDays = 36500

// ChatRule is an organisation's rule for the chats on its NODEs.
type ChatRule struct {
	KeepDays     int    `json:"keep_days"`   // kept at least so long after the last message
	DeleteDays   int    `json:"delete_days"` // deleted so long after it; 0: never
	PeopleDelete string `json:"people_delete"`
	// Unrecorded: people may chat without the chat being saved.
	Unrecorded bool `json:"unrecorded"`
	// Hold: nothing is removed now, whatever the rest says.
	Hold bool `json:"hold"`
}

// FreeChats is the rule of an organisation that has made none.
func FreeChats() ChatRule { return ChatRule{PeopleDelete: PeopleDeleteYes} }

// unknownChats counts while the organisation's rule isn't known.
func unknownChats() ChatRule { return ChatRule{PeopleDelete: PeopleDeleteList, Hold: true} }

// KnownChats is r, or the rule for "not known" when r is nil or has a value
// that this version doesn't know.
func KnownChats(r *ChatRule) ChatRule {
	if r == nil || r.KeepDays < 0 || r.DeleteDays < 0 || r.KeepDays > MaxChatDays || r.DeleteDays > MaxChatDays {
		return unknownChats()
	}
	switch r.PeopleDelete {
	case PeopleDeleteYes, PeopleDeleteList, PeopleDeleteNo:
		return *r
	}
	return unknownChats()
}

// decides: the organisation leaves the person no choice about the time.
func (r ChatRule) decides() bool {
	return r.KeepDays > 0 || r.DeleteDays > 0 || r.PeopleDelete != PeopleDeleteYes || r.Hold
}

// Removal says when a chat of the organisation is removed: days after its last
// message, or never (ever false). hidden: the person took it off the list.
func (r ChatRule) Removal(hidden bool) (days int, ever bool) {
	switch {
	case r.Hold:
		return 0, false
	case hidden && r.PeopleDelete == PeopleDeleteYes:
		return r.KeepDays, true
	case r.DeleteDays == 0:
		return 0, false
	}
	return max(r.DeleteDays, r.KeepDays), true
}

// Chats is what counts on this NODE now.
type Chats struct {
	// DeleteDays: the person's own chats are deleted so long after the last
	// message; 0: never. It counts for the organisation's chats too unless
	// SetByOrganisation.
	DeleteDays        int  `json:"delete_days"`
	SetByOrganisation bool `json:"set_by_organisation"`
	// Unsaved: the person may chat without the chat being saved.
	Unsaved bool `json:"unsaved_allowed"`
}

func chatsInForce(local Settings, org *ChatRule) Chats {
	c := Chats{Unsaved: true}
	if local.ChatDeleteDays != nil {
		c.DeleteDays = *local.ChatDeleteDays
	}
	if org != nil {
		c.SetByOrganisation, c.Unsaved = org.decides(), org.Unrecorded
	}
	return c
}

func checkChatDays(days *int) error {
	if days != nil && (*days < 0 || *days > MaxChatDays) {
		return fmt.Errorf("chat_delete_days is a number of days from 0 (never) to %d", MaxChatDays)
	}
	return nil
}

// chatDaysAllowed refuses the person's own time where the organisation decides.
func chatDaysAllowed(days *int, org *Org) error {
	if days != nil && KnownChats(org.Chats).decides() {
		return fmt.Errorf("how long chats are kept is %w", ErrSetByOrganisation)
	}
	return nil
}
