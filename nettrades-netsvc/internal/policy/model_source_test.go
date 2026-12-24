package policy

import (
	"os"
	"path/filepath"
	"testing"
)

// #310: where the NODE gets models. A NODE on its own may use the internet
// (Hugging Face search and the catalogue). An enrolled NODE follows its
// Coordinator. Anything the NODE can't read is the strictest source, cache.

func TestStandaloneNodeMayUseTheInternet(t *testing.T) {
	if e := Combine(DefaultSettings(), false, nil, t0); e.ModelSource != SourceInternet {
		t.Fatalf("standalone model source = %q", e.ModelSource)
	}
}

func TestEnrolledNodeFollowsTheCoordinatorsSource(t *testing.T) {
	for _, src := range []string{SourceInternet, SourceCatalogue, SourceCache} {
		o := org(ModeSovereign, DefaultFormats(), t0)
		o.ModelSource = src
		e := Combine(DefaultSettings(), true, o, t0)
		if e.ModelSource != src || e.Organisation == nil || e.Organisation.ModelSource != src {
			t.Fatalf("%s: effective = %+v", src, e)
		}
	}
}

func TestAnUnknownOrMissingSourceIsCacheOnly(t *testing.T) {
	for _, src := range []string{"", "hf", "Internet"} {
		o := org(ModeSovereign, DefaultFormats(), t0)
		o.ModelSource = src
		if e := Combine(DefaultSettings(), true, o, t0); e.ModelSource != SourceCache {
			t.Fatalf("%q: model source = %q, want cache", src, e.ModelSource)
		}
	}
	if KnownSource(SourceCatalogue) != SourceCatalogue || KnownSource("x") != SourceCache {
		t.Fatal("KnownSource")
	}
}

func TestBeforeTheFirstAnswerAnEnrolledNodeIsCacheOnly(t *testing.T) {
	if e := Combine(DefaultSettings(), true, nil, t0); e.ModelSource != SourceCache {
		t.Fatalf("before the first answer: %q", e.ModelSource)
	}
}

func TestSourceAllows(t *testing.T) {
	cases := []struct {
		src, want string
		ok        bool
	}{
		{SourceInternet, SourceInternet, true}, {SourceInternet, SourceCatalogue, true},
		{SourceCatalogue, SourceInternet, false}, {SourceCatalogue, SourceCatalogue, true},
		{SourceCache, SourceInternet, false}, {SourceCache, SourceCatalogue, false},
		{"junk", SourceCatalogue, false},
	}
	for _, c := range cases {
		if got := SourceAllows(c.src, c.want); got != c.ok {
			t.Errorf("SourceAllows(%q, %q) = %v", c.src, c.want, got)
		}
	}
}

func TestTheSourceIsKeptAcrossRestartsAndAnUnreadableFileIsCacheOnly(t *testing.T) {
	dir := t.TempDir()
	s, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	o := *org(ModeSovereign, DefaultFormats(), t0)
	o.ModelSource = SourceInternet
	if err := s.SetOrg(o); err != nil {
		t.Fatal(err)
	}
	s2, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	if got := s2.Effective(t0).ModelSource; got != SourceInternet {
		t.Fatalf("after a restart: %q", got)
	}
	if err := os.WriteFile(filepath.Join(dir, orgFile), []byte("{not json"), 0o600); err != nil {
		t.Fatal(err)
	}
	s3, err := Open(dir, true)
	if err != nil {
		t.Fatal(err)
	}
	if got := s3.Effective(t0).ModelSource; got != SourceCache {
		t.Fatalf("unreadable stored policy: %q", got)
	}
}
