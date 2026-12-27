package history

import (
	"errors"
	"reflect"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
)

const here, elsewhere = "ca-here", "ca-elsewhere"

// belongs makes the computer one of an organisation with this rule.
func (s *setup) belongs(organisation string, rule policy.ChatRule) {
	s.what = Rules{Organisation: organisation, Rule: rule}
}

func (s *setup) days(n int) { s.clock = s.clock.Add(time.Duration(n) * day) }

// tidyFor lets days go by as they do on a computer that is used.
func (s *setup) tidyFor(days int) (n int64) {
	s.t.Helper()
	for range days {
		s.days(1)
		some, err := s.Tidy(ctx)
		if err != nil {
			s.t.Fatal(err)
		}
		n += some
	}
	return n
}

func (s *setup) list() (ids []string) {
	s.t.Helper()
	l, err := s.List(ctx, nil, 0)
	if err != nil {
		s.t.Fatal(err)
	}
	for _, c := range l {
		ids = append(ids, c.ID[len(c.ID)-1:])
	}
	return ids
}

func (s *setup) stored() (n int) {
	s.t.Helper()
	if err := s.db.QueryRowContext(ctx, "SELECT count(*) FROM conversation").Scan(&n); err != nil {
		s.t.Fatal(err)
	}
	return n
}

func rule(keep, remove int, people string) policy.ChatRule {
	return policy.ChatRule{KeepDays: keep, DeleteDays: remove, PeopleDelete: people}
}

func TestNothingIsDeletedByItselfUntilThePersonChoosesATime(t *testing.T) {
	s := start(t)
	s.save(1, "a", 0, said("Quokka words"))
	if n := s.tidyFor(1000); n != 0 {
		t.Fatalf("%d were deleted", n)
	}
	s.save(2, "b", 0, said("x"))
	s.what.DeleteDays = 30
	if n := s.tidyFor(1); n != 1 || !reflect.DeepEqual(s.list(), []string{"2"}) {
		t.Fatalf("%d were deleted, left: %v", n, s.list())
	}
	if s.inFiles([]byte("Quokka")) {
		t.Error("the text is still in a file")
	}
	// What is used stays: the time begins with the last message.
	s.tidyFor(20)
	s.save(2, "", 1, said("", "y")[1:])
	if n := s.tidyFor(20); n != 0 {
		t.Error("a conversation that was used 20 days ago was deleted")
	}
	if n := s.tidyFor(11); n != 1 {
		t.Error("it wasn't deleted after its time")
	}
}

func TestAClockThatJumpsDeletesNothingForADay(t *testing.T) {
	s := start(t)
	s.save(1, "a", 0, said("x"))
	s.what.DeleteDays = 7
	s.tidyFor(1)
	start := s.clock
	for _, jump := range []int{3650, -9000} {
		s.days(jump)
		if n, err := s.Tidy(ctx); n != 0 || err != nil {
			t.Fatalf("after %d days: %d, %v", jump, n, err)
		}
		s.clock = s.clock.Add(20 * time.Hour)
		if n, err := s.Tidy(ctx); n != 0 || err != nil {
			t.Fatalf("20 hours later: %d, %v", n, err)
		}
		s.clock = start
		if n, err := s.Tidy(ctx); n != 0 || err != nil {
			t.Fatalf("with the right time again: %d, %v", n, err)
		}
	}
	// A long holiday is no reason to keep it for ever.
	s.days(60)
	s.tidyFor(2)
	if left := s.stored(); left != 0 {
		t.Error("it is still there")
	}
}

func TestWhatDeletingDoesInAnOrganisation(t *testing.T) {
	for _, c := range []struct {
		name   string
		rule   policy.ChatRule
		answer string
		gone   int // days after the last message until nothing is stored; -1: never
	}{
		{"no rule", policy.FreeChats(), DeleteYes, 0},
		{"kept 90 days", rule(90, 0, "yes"), DeleteKept, 90},
		{"only from the list", rule(0, 0, "list"), DeleteKept, -1},
		{"only from the list, deleted after 200 days", rule(0, 200, "list"), DeleteKept, 200},
		{"kept longer than it is deleted after", rule(300, 200, "list"), DeleteKept, 300},
		{"not allowed", rule(0, 0, "no"), DeleteNo, -1},
		{"not allowed, deleted after 50 days", rule(0, 50, "no"), DeleteNo, 50},
		{"a hold", policy.ChatRule{DeleteDays: 5, PeopleDelete: "yes", Hold: true}, DeleteKept, -1},
		{"not known", policy.KnownChats(nil), DeleteKept, -1},
		{"a value of a newer version", policy.KnownChats(&policy.ChatRule{PeopleDelete: "sometimes"}), DeleteKept, -1},
	} {
		t.Run(c.name, func(t *testing.T) {
			s := start(t)
			s.belongs(here, c.rule)
			if got := s.save(1, "a", 0, said("x")); got.Delete != c.answer || got.Own {
				t.Errorf("delete = %q, own = %v, want %q and false", got.Delete, got.Own, c.answer)
			}
			kept, err := s.Delete(ctx, id(1))
			if kept != (c.answer == DeleteKept) || errors.Is(err, ErrKept) != (c.answer == DeleteNo) {
				t.Fatalf("Delete = %v, %v", kept, err)
			}
			if listed := len(s.list()) > 0; listed != (c.answer == DeleteNo) {
				t.Errorf("in the list: %v", listed)
			}
			if _, _, err := s.Get(ctx, id(1)); errors.Is(err, ErrNotFound) != (c.answer != DeleteNo) {
				t.Errorf("Get: %v", err)
			}
			if c.answer == DeleteKept {
				if _, err := s.Save(ctx, id(1), "", 1, said("y")); !errors.Is(err, ErrNotFound) {
					t.Errorf("a deleted conversation goes on: %v", err)
				}
				if _, err := s.Delete(ctx, id(1)); !errors.Is(err, ErrNotFound) {
					t.Errorf("deleted twice: %v", err)
				}
			}
			days := 0
			for ; s.stored() > 0 && days < 400; days++ {
				s.tidyFor(1)
			}
			if c.gone == -1 && days < 400 || c.gone >= 0 && days != c.gone {
				t.Errorf("removed after %d days, want %d", days, c.gone)
			}
		})
	}
}

func TestAnOrganisationsRuleIsForItsOwnConversationsOnly(t *testing.T) {
	s := start(t)
	s.save(1, "mine", 0, said("x"))
	s.belongs(elsewhere, rule(0, 0, "no"))
	s.save(2, "of another organisation", 0, said("x"))
	s.belongs(here, rule(0, 40, "no"))
	s.save(1, "", 1, said("", "y")[1:]) // it goes on, and stays the person's
	s.save(3, "theirs", 0, said("x"))
	l, err := s.List(ctx, nil, 0)
	if err != nil || len(l) != 3 {
		t.Fatal(l, err)
	}
	for i, want := range []Conversation{{Own: false, Delete: DeleteNo}, {Own: true, Delete: DeleteYes}, {Own: true, Delete: DeleteYes}} {
		if l[i].Own != want.Own || l[i].Delete != want.Delete {
			t.Errorf("%s: own %v, delete %q", l[i].Title, l[i].Own, l[i].Delete)
		}
	}
	if d, err := s.DeleteAll(ctx); err != nil || d != (Deleted{Deleted: 2, Refused: 1}) {
		t.Errorf("DeleteAll = %+v, %v", d, err)
	}
	if n := s.tidyFor(41); n != 1 {
		t.Errorf("%d were removed by the rule", n)
	}
	// The person's own time: for their own ones, whatever the rule says.
	s.save(4, "mine", 0, said("x"))
	s.what.Organisation = ""
	s.save(5, "mine", 0, said("x"))
	s.belongs(here, rule(0, 0, "no"))
	s.what.DeleteDays = 10
	if n := s.tidyFor(11); n != 1 || !reflect.DeepEqual(s.list(), []string{"4"}) {
		t.Errorf("%d were removed, left: %v", n, s.list())
	}
}

func TestThePersonsTimeCountsWhereTheOrganisationLeavesIt(t *testing.T) {
	s := start(t)
	s.belongs(here, policy.FreeChats())
	s.what.DeleteDays, s.what.Everywhere = 10, true
	s.save(1, "a", 0, said("x"))
	if n := s.tidyFor(11); n != 1 {
		t.Errorf("%d were removed", n)
	}
}

func TestDeletingAllInAnOrganisation(t *testing.T) {
	s := start(t)
	s.save(1, "mine", 0, said("Quokka"))
	s.belongs(here, rule(30, 0, "yes"))
	s.save(2, "theirs", 0, said("Numbat"))
	s.restart() // without the key at hand
	if d, err := s.DeleteAll(ctx); err != nil || d != (Deleted{Deleted: 1, Kept: 1}) {
		t.Fatalf("DeleteAll = %+v, %v", d, err)
	}
	if len(s.list()) != 0 || s.stored() != 1 {
		t.Errorf("listed %v, stored %d", s.list(), s.stored())
	}
	// The key must still fit what is kept.
	s.save(3, "theirs", 0, said("x"))
	if n := s.tidyFor(31); n != 1 || !reflect.DeepEqual(s.list(), []string{"3"}) {
		t.Errorf("%d were removed, left: %v", n, s.list())
	}
}

func TestAfterLeavingTheRuleEnds(t *testing.T) {
	s := start(t)
	s.belongs(here, rule(0, 0, "no"))
	s.save(1, "a", 0, said("x"))
	s.belongs(here, rule(500, 0, "yes"))
	s.save(2, "b", 0, said("x"))
	if _, err := s.Delete(ctx, id(2)); err != nil {
		t.Fatal(err)
	}
	s.what = Rules{}
	if n := s.tidyFor(1); n != 1 {
		t.Errorf("%d were removed: what the person deleted has nothing that keeps it", n)
	}
	if _, err := s.Delete(ctx, id(1)); err != nil || s.stored() != 0 {
		t.Errorf("Delete: %v, stored %d", err, s.stored())
	}
}

func TestAChangedMessageLeavesWhatWasSaidWhereTheRuleKeepsIt(t *testing.T) {
	s := start(t)
	s.belongs(here, rule(90, 0, "yes"))
	first := said("How?", "Like this.", "And then?", "So.")
	s.save(1, "a", 0, first)
	// The same again, and the same with more, replace nothing.
	s.save(1, "", 1, first[1:])
	s.save(1, "", 3, append(first[3:4:4], said("Thanks.")...))
	if n := s.stored(); n != 1 {
		t.Fatalf("%d are stored: saving the same again made a copy", n)
	}
	s.save(1, "", 2, said("But why?", "Because."))
	if got := s.texts(1); got != "How?|Like this.|But why?|Because." {
		t.Errorf("the conversation is now %q", got)
	}
	if len(s.list()) != 1 || s.stored() != 2 {
		t.Fatalf("listed %v, stored %d", s.list(), s.stored())
	}
	var copied string
	if err := s.db.QueryRowContext(ctx, "SELECT id FROM conversation WHERE hidden_at IS NOT NULL").Scan(&copied); err != nil {
		t.Fatal(err)
	}
	if _, err := s.db.ExecContext(ctx, "UPDATE conversation SET hidden_at = NULL"); err != nil {
		t.Fatal(err)
	}
	c, m, err := s.Get(ctx, copied)
	if err != nil || c.Title != "a" || len(m) != 5 || m[2].Content != "And then?" || m[4].Content != "Thanks." {
		t.Errorf("the copy: %+v %v, %v", c, m, err)
	}
	// On a computer of nobody else, nothing is copied.
	s.what = Rules{}
	s.save(2, "b", 0, first)
	s.save(2, "", 0, said("New"))
	if n := s.stored(); n != 3 {
		t.Errorf("%d are stored, want 3", n)
	}
}
