package agent

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestChoosingFolders(t *testing.T) {
	r := aRunner(t, nil).Record
	ctx := context.Background()
	base := put(t, map[string]string{"me/reports/a": "", "me/.notes/a": "", "other/reports/a": "", "me/node/node.db": ""}).Path
	at := func(p string) string { return filepath.Join(base, filepath.FromSlash(p)) }
	r.home, r.never = at("me"), []string{at("me/node")}
	for _, bad := range []string{"", "reports", at("me"), base, filepath.VolumeName(base) + string(filepath.Separator), at("none"), at("me/reports/a"), at("me/node"), at("me/reports/../node")} {
		if err := r.Choose(ctx, []string{at("other"), bad}); !errors.Is(err, ErrFolder) {
			t.Errorf("%q: %v", bad, err)
		}
	}
	if err := r.Choose(ctx, make([]string, MaxFolders+1)); !errors.Is(err, ErrFolder) {
		t.Errorf("too many: %v", err)
	}
	if err := r.Choose(ctx, []string{at("me/reports"), at("other/reports"), at("me/.notes"), at("me/reports")}); err != nil {
		t.Fatal(err)
	}
	all, err := r.Folders(ctx)
	if err != nil || len(all) != 3 || all[0].Name != "reports" || all[1].Name != "reports-2" || all[2].Name != "notes" || all[1].Path != at("other/reports") {
		t.Errorf("%+v %v", all, err)
	}
	if err := r.Choose(ctx, []string{}); err != nil {
		t.Fatal(err)
	}
	if all, _ := r.Folders(ctx); len(all) != 0 {
		t.Errorf("%+v", all)
	}
}

func TestTheRecordIsKeptForATime(t *testing.T) {
	r := aRunner(t, nil).Record
	ctx := context.Background()
	now := time.Now()
	r.now = func() time.Time { return now }
	for _, c := range []struct {
		tool  string
		after time.Duration
	}{{"old", 0}, {"mid", 89 * 24 * time.Hour}, {"new", 2 * 24 * time.Hour}} {
		now = now.Add(c.after)
		if err := r.Add(ctx, Call{Tool: c.tool}); err != nil {
			t.Fatal(err)
		}
	}
	calls, err := r.Calls(ctx)
	if err != nil || len(calls) != 2 || calls[0].Tool != "new" || calls[1].Tool != "mid" {
		t.Errorf("%+v %v", calls, err)
	}
}

// What was looked for is in no file of the NODE.
func TestTheRecordHasNoArguments(t *testing.T) {
	r := aRunner(t, map[string]string{"a.txt": "x"})
	e := anEngine(t, step{items: []string{calls("search_files", `{"text":"UnmistakableWord"}`)}}, step{items: []string{says("No.")}})
	ran(t, r, e, parsed(t, question+`}`))
	var file string
	if err := r.Record.db.QueryRow("SELECT file FROM pragma_database_list WHERE name = 'main'").Scan(&file); err != nil {
		t.Fatal(err)
	}
	for _, p := range []string{file, file + "-wal"} {
		if b, _ := os.ReadFile(p); strings.Contains(string(b), "UnmistakableWord") {
			t.Errorf("it is in %s", p)
		}
	}
}
