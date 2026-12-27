package policy

import (
	"strings"
	"testing"
)

// #616: which models a computer of an organisation may run.

var one, two = strings.Repeat("1", 64), strings.Repeat("2", 64)

func TestAnOrganisationChoosesWhichModelsRun(t *testing.T) {
	list := []OwnModel{{"One", one}, {"Two", two}}
	cases := []struct {
		name     string
		rule     *OwnModels
		one, two bool
		free     bool
	}{
		{"any", &OwnModels{Choice: OwnModelsAny}, true, true, true},
		{"listed", &OwnModels{OwnModelsListed, list[:1]}, true, false, false},
		{"none", &OwnModels{OwnModelsListed, nil}, false, false, false},
		{"fixed", &OwnModels{OwnModelsFixed, list[1:]}, false, true, false},
		{"from before there was a rule", nil, true, true, true},
		// What can't be read allows nothing.
		{"two that are fixed", &OwnModels{OwnModelsFixed, list}, false, false, false},
		{"another choice", &OwnModels{"new", list}, false, false, false},
		{"not a digest", &OwnModels{OwnModelsListed, []OwnModel{list[0], {"Bad", "x"}}}, false, false, false},
	}
	for _, c := range cases {
		o := org(ModeSovereign, DefaultFormats(), t0)
		o.OwnModels = c.rule
		e := Combine(DefaultSettings(), true, o, t0)
		r := e.OwnModels
		if r.Allows(one) != c.one || r.Allows(two) != c.two || r.Free() != c.free || r.Allows("") != c.free {
			t.Errorf("%s: %+v", c.name, r)
		}
		if e.Organisation.OwnModels.Choice != r.Choice {
			t.Errorf("%s: the organisation's rule isn't shown: %+v", c.name, e.Organisation)
		}
		if !c.free && r.Refusal() == "" {
			t.Errorf("%s: no reason", c.name)
		}
	}
	if !Combine(DefaultSettings(), false, nil, t0).OwnModels.Free() {
		t.Error("a NODE alone runs any model")
	}
	if Combine(DefaultSettings(), true, nil, t0).OwnModels.Free() {
		t.Error("before the first answer nothing is known")
	}
}
