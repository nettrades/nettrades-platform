package policy

import "testing"

func TestHowLongAModelStaysLoaded(t *testing.T) {
	for _, enrolled := range []bool{false, true} {
		dir := t.TempDir()
		s, err := Open(dir, enrolled)
		if err != nil {
			t.Fatal(err)
		}
		for _, c := range []struct {
			body string
			want int
		}{{`{}`, 60}, {`{"unload_after_minutes": 5}`, 5}, {`{"unload_after_minutes": 0}`, 0}, {`{"unload_after_minutes": 1440}`, 1440}} {
			if err := patch(t, s, c.body); err != nil {
				t.Fatal(err)
			}
			if got := s.Effective(t0).UnloadAfterMinutes; got != c.want {
				t.Errorf("%s: %d", c.body, got)
			}
		}
		for _, bad := range []string{"-1", "1", "4", "1441", "1.5", `"60"`, "true"} {
			if err := patch(t, s, `{"unload_after_minutes": `+bad+`}`); err == nil {
				t.Errorf("%s was taken", bad)
			}
		}
		// Kept over a restart, until the choice is taken back.
		if s, err = Open(dir, enrolled); err != nil || s.Effective(t0).UnloadAfterMinutes != 1440 {
			t.Errorf("after a restart: %v", err)
		}
		if err := patch(t, s, `{"unload_after_minutes": null}`); err != nil || s.Effective(t0).UnloadAfterMinutes != 60 {
			t.Errorf("taken back: %v", err)
		}
	}
}

func TestWhetherItAnswersOtherPeople(t *testing.T) {
	s, err := Open(t.TempDir(), true)
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		body string
		want bool
	}{{`{}`, true}, {`{"answer_others": false}`, false}, {`{"stay_awake": true}`, false}, {`{"answer_others": null}`, true}} {
		if err := patch(t, s, c.body); err != nil {
			t.Fatal(err)
		}
		if got := s.Effective(t0).AnswerOthers; got != c.want {
			t.Errorf("%s: %v", c.body, got)
		}
	}
	if err := patch(t, s, `{"answer_others": 1}`); err == nil {
		t.Error("a number was taken")
	}
}

func TestWhetherTheComputerStaysAwake(t *testing.T) {
	for _, enrolled := range []bool{false, true} {
		s, err := Open(t.TempDir(), enrolled)
		if err != nil {
			t.Fatal(err)
		}
		for _, c := range []struct {
			body string
			want bool
		}{{`{}`, true}, {`{"stay_awake": false}`, false}, {`{"unload_after_minutes": 5}`, false}, {`{"stay_awake": null}`, true}} {
			if err := patch(t, s, c.body); err != nil {
				t.Fatal(err)
			}
			if got := s.Effective(t0).StayAwake; got != c.want {
				t.Errorf("%s: %v", c.body, got)
			}
		}
		if err := patch(t, s, `{"stay_awake": "yes"}`); err == nil {
			t.Error("a word was taken")
		}
	}
}

// #173: the temperature limit is kept, and null takes the default again.
func TestTheTemperatureLimitIsKept(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir, false)
	if err != nil {
		t.Fatal(err)
	}
	if err := patch(t, s, `{"temperature_limit": 60}`); err != nil {
		t.Fatal(err)
	}
	if s, err = Open(dir, true); err != nil || s.Effective(t0).TemperatureLimit != 60 {
		t.Fatalf("after a start: %v, %d", err, s.Effective(t0).TemperatureLimit)
	}
	if err := patch(t, s, `{"temperature_limit": null}`); err != nil || s.Effective(t0).TemperatureLimit != DefaultTemperature {
		t.Errorf("the default: %v, %d", err, s.Effective(t0).TemperatureLimit)
	}
}

// #173: when nobody is at the computer is kept, and null takes the default.
func TestWhenNobodyIsThereIsKept(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir, false)
	if err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{"4", "121", "7.5", `"15"`} {
		if err := patch(t, s, `{"away_after_minutes": `+bad+`}`); err == nil {
			t.Errorf("%s is taken", bad)
		}
	}
	if err := patch(t, s, `{"away_after_minutes": 30}`); err != nil {
		t.Fatal(err)
	}
	if s, err = Open(dir, true); err != nil || s.Effective(t0).AwayAfterMinutes != 30 {
		t.Fatalf("after a start: %v, %d", err, s.Effective(t0).AwayAfterMinutes)
	}
	if err := patch(t, s, `{"away_after_minutes": null}`); err != nil || s.Effective(t0).AwayAfterMinutes != DefaultAwayMinutes {
		t.Errorf("the default: %v, %d", err, s.Effective(t0).AwayAfterMinutes)
	}
}
