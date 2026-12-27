package policy

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func patch(t *testing.T, s *Store, body string) error {
	t.Helper()
	var p Patch
	if err := json.Unmarshal([]byte(body), &p); err != nil {
		return err
	}
	return s.Apply(p)
}

func TestAPersonChoosesHowLongTheirChatsStay(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir, false)
	if err != nil {
		t.Fatal(err)
	}
	if got := s.Effective(t0).Chats; got != (Chats{Unsaved: true}) {
		t.Errorf("at first: %+v", got)
	}
	if err := patch(t, s, `{"chat_delete_days": 30}`); err != nil {
		t.Fatal(err)
	}
	if err := patch(t, s, `{"memory_check": "strict"}`); err != nil { // another setting leaves it alone
		t.Fatal(err)
	}
	if s, err = Open(dir, false); err != nil || s.Effective(t0).Chats.DeleteDays != 30 {
		t.Errorf("after a restart: %+v, %v", s.Effective(t0).Chats, err)
	}
	for _, bad := range []string{"-1", "36501", "1.5", `"30"`, "true"} {
		if err := patch(t, s, `{"chat_delete_days": `+bad+`}`); err == nil {
			t.Errorf("%s was accepted", bad)
		}
	}
	for _, never := range []string{"0", "null"} {
		if err := patch(t, s, `{"chat_delete_days": `+never+`}`); err != nil || s.Effective(t0).Chats.DeleteDays != 0 {
			t.Errorf("%s: %v, %+v", never, err, s.Effective(t0).Chats)
		}
	}
}

func TestTheOrganisationsRuleForChats(t *testing.T) {
	for _, c := range []struct {
		name  string
		rule  *ChatRule
		set   bool // the organisation decides
		plain bool // people may chat without saving
	}{
		{"none", &ChatRule{PeopleDelete: "yes"}, false, false},
		{"chats without saving allowed", &ChatRule{PeopleDelete: "yes", Unrecorded: true}, false, true},
		{"kept", &ChatRule{PeopleDelete: "yes", KeepDays: 90}, true, false},
		{"deleted after a time", &ChatRule{PeopleDelete: "yes", DeleteDays: 90}, true, false},
		{"people can't delete", &ChatRule{PeopleDelete: "no"}, true, false},
		{"a hold", &ChatRule{PeopleDelete: "yes", Hold: true}, true, false},
		{"not known", nil, true, false},
		{"a value of a newer version", &ChatRule{PeopleDelete: "maybe", Unrecorded: true}, true, false},
		{"a time that is none", &ChatRule{PeopleDelete: "yes", KeepDays: -1, Unrecorded: true}, true, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			dir := t.TempDir()
			s, err := Open(dir, true)
			if err != nil {
				t.Fatal(err)
			}
			if err := s.SetOrg(Org{Mode: ModeSovereign, Chats: c.rule, ReceivedAt: t0}); err != nil {
				t.Fatal(err)
			}
			if s, err = Open(dir, true); err != nil { // it counts without a connection too
				t.Fatal(err)
			}
			e := s.Effective(t0.AddDate(1, 0, 0))
			if e.Chats.SetByOrganisation != c.set || e.Chats.Unsaved != c.plain {
				t.Errorf("chats = %+v", e.Chats)
			}
			if err := patch(t, s, `{"chat_delete_days": 7}`); errors.Is(err, ErrSetByOrganisation) != c.set {
				t.Errorf("the person's own time: %v", err)
			}
		})
	}
}

func TestBeforeTheRuleIsKnownNothingIsDeleted(t *testing.T) {
	dir := t.TempDir()
	first, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, orgFile), []byte("{broken"), 0o600); err != nil {
		t.Fatal(err)
	}
	broken, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	for name, s := range map[string]*Store{"no answer yet": first, "a file that can't be read": broken} {
		r := s.Effective(t0).Organisation.Chats
		for _, hidden := range []bool{false, true} {
			if _, ever := r.Removal(hidden); ever {
				t.Errorf("%s: something is removed", name)
			}
		}
	}
}
