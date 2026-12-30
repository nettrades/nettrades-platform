package agent

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python/pythontest"
)

const askCode = `{"model":"m","input":"How much is it?","tools":[{"type":"mcp","server_label":"python"}]}`

func withCode(t *testing.T) (*Runner, string) {
	t.Helper()
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	folder := t.TempDir()
	for name, text := range map[string]string{"sales.csv": "city,amount\nWien,10\nLinz,20.5\n", ".hidden": "SECRET"} {
		if err := os.WriteFile(filepath.Join(folder, name), []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	r := &Runner{Record: NewRecord(serverDB(t), t.TempDir()), Allowed: func() error { return nil },
		Python: &python.Runner{Self: self, Python: pythontest.Zip(t), Folder: filepath.Join(t.TempDir(), "runs")}}
	if err := r.Record.Choose(t.Context(), []string{folder}); err != nil {
		t.Fatal(err)
	}
	return r, filepath.Base(folder)
}

func TestTheModelRunsCode(t *testing.T) {
	r, folder := withCode(t)
	code := func(code string, files ...string) string {
		b, _ := json.Marshal(map[string]any{"code": code, "files": files})
		return calls("run_python", string(b))
	}
	sum := "import csv\nprint(sum(float(r['amount']) for r in csv.DictReader(open('sales.csv'))))"
	e := anEngine(t,
		step{items: []string{code("print(6 * 7)"), code("1 / 0"), code("a = 1")}},
		step{items: []string{code(sum, folder+"/sales.csv"), code("1", folder+"/.hidden"), code("1", "/etc/passwd"), code("1", folder)}},
		step{items: []string{says("30.5")}})
	got, w := ran(t, r, e, parsed(t, strings.Replace(askCode, `[{`, `[{"type":"mcp","server_label":"nettrades"},{`, 1)))
	if got.Status != "completed" || len(got.Output) != 8 {
		t.Fatalf("%s", w.Body)
	}
	for i, want := range []string{"42", "line 1: 1 / 0\nZeroDivisionError", "printed nothing", "30.5", "there is no file", "there is no file", "there is no file"} {
		o := got.Output[i]
		said := ""
		if o.Output != nil {
			said = *o.Output
		}
		if o.Error != nil {
			said = *o.Error
		}
		if !strings.Contains(said, want) || strings.Contains(said, "SECRET") {
			t.Errorf("%d: %q", i, said)
		}
	}
	if !strings.Contains(w.Body.String(), `"server_label":"python"`) || !strings.Contains(e.steps()[0]["instructions"].(string), "run_python") {
		t.Fatalf("%s", w.Body)
	}
	made, err := r.Record.Calls(t.Context())
	if err != nil || len(made) != 7 || made[0].Tool != "run_python" {
		t.Fatalf("%+v %v", made, err)
	}
}

// Files go to the code only where the person turned their folders on.
func TestCodeWithoutTheFolders(t *testing.T) {
	r, folder := withCode(t)
	arguments, _ := json.Marshal(map[string]any{"code": "1", "files": []string{folder + "/sales.csv"}})
	e := anEngine(t, step{items: []string{calls("run_python", string(arguments))}}, step{items: []string{says("No.")}})
	got, w := ran(t, r, e, parsed(t, askCode))
	if got.Output[0].Error == nil || !strings.Contains(*got.Output[0].Error, "hasn't turned on their folders") {
		t.Fatalf("%s", w.Body)
	}
	if tools := e.steps()[0]["tools"].([]any); len(tools) != 1 {
		t.Fatalf("%v", tools)
	}
}

func TestWhenNoCodeRuns(t *testing.T) {
	r, _ := withCode(t)
	r.Allowed = func() error { return errors.New("not on this computer") }
	e := anEngine(t, step{items: []string{calls("run_python", `{"code":"print(1)"}`)}}, step{items: []string{says("No.")}})
	got, w := ran(t, r, e, parsed(t, askCode))
	if got.Output[0].Error == nil || !strings.Contains(*got.Output[0].Error, "not on this computer") {
		t.Fatalf("%s", w.Body)
	}
	r.Allowed = func() error { return nil }
	r.Python.Python = filepath.Join(t.TempDir(), "gone.zip")
	if err := r.CanRun(); !errors.Is(err, python.ErrMissing) {
		t.Fatal(err)
	}
	r.Python = nil
	if err := r.CanRun(); !errors.Is(err, python.ErrMissing) {
		t.Fatal(err)
	}
	if _, err := Parse([]byte(strings.Replace(askCode, `"python"`, `"python","allowed_tools":["other"]`, 1))); err == nil {
		t.Fatal("another tool was taken")
	}
}
