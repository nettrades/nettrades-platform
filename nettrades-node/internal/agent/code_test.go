package agent

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python/pythontest"
)

const askCode = `{"model":"m","input":"How much is it?","tools":[{"type":"mcp","server_label":"code"}]}`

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
	sum := "import csv\nprint(sum(float(r['amount']) for r in csv.DictReader(open('" + folder + "/sales.csv'))))"
	e := anEngine(t,
		step{items: []string{code("print(6 * 7)"), code("1 / 0"), code("a = 1")}},
		step{items: []string{code(sum, folder+"/sales.csv"), code(sum), code("1", folder+"/.hidden"), code("1", "/etc/passwd"), code("1", folder)}},
		step{items: []string{says("30.5")}})
	got, w := ran(t, r, e, parsed(t, strings.Replace(askCode, `[{`, `[{"type":"mcp","server_label":"nettrades"},{`, 1)))
	if got.Status != "completed" || len(got.Output) != 9 {
		t.Fatalf("%s", w.Body)
	}
	for i, want := range []string{"42", "line 1: 1 / 0\nZeroDivisionError", "printed nothing", "30.5", "names it in \"files\"", "there is no file", "there is no file", "there is no file"} {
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
	if !strings.Contains(w.Body.String(), `"server_label":"code"`) || !strings.Contains(e.steps()[0]["instructions"].(string), "run_python") {
		t.Fatalf("%s", w.Body)
	}
	made, err := r.Record.Calls(t.Context())
	if err != nil || len(made) != 8 || made[0].Tool != "run_python" {
		t.Fatalf("%+v %v", made, err)
	}
}

// A long table is shown by its beginning, so that the model lets code read it.
func TestATableIsForTheCode(t *testing.T) {
	r, folder := withCode(t)
	folders, err := r.Record.Folders(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	rows := "city,amount\n" + strings.Repeat("Wien,10\n", 2000)
	for name, text := range map[string]string{"long.CSV": rows, "long.txt": rows} {
		if err := os.WriteFile(filepath.Join(folders[0].Path, name), []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	read := func(name string, from int) string {
		return calls("read_file", fmt.Sprintf(`{"path":%q,"from_line":%d}`, folder+"/"+name, from))
	}
	four := step{items: []string{read("long.CSV", 1), read("long.CSV", 1990), read("long.txt", 1), read("sales.csv", 1)}}
	files := strings.Replace(askCode, `[{`, `[{"type":"mcp","server_label":"nettrades"},{`, 1)
	got, w := ran(t, r, anEngine(t, four, step{items: []string{says("Yes.")}}), parsed(t, files))
	if len(got.Output) != 5 {
		t.Fatalf("%s", w.Body)
	}
	table := *got.Output[0].Output
	if strings.Count(table, "\n") != firstLines || !strings.Contains(table, `"files": ["`+folder+`/long.CSV"]`) {
		t.Errorf("the table: %q", table)
	}
	for i, lines := range []int{0, 12, 1000, 3} {
		if out := *got.Output[i].Output; i > 0 && (strings.Contains(out, "only the beginning") || strings.Count(out, "\n") < lines) {
			t.Errorf("%d: %q", i, out)
		}
	}
	// Without code it is read as any other file.
	without, _ := ran(t, r, anEngine(t, step{items: []string{read("long.CSV", 1)}}, step{items: []string{says("Yes.")}}), parsed(t, strings.Replace(askCode, `"code"`, `"nettrades"`, 1)))
	if out := *without.Output[0].Output; strings.Count(out, "\n") < 1000 {
		t.Errorf("without code: %q", out)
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
	if _, err := Parse([]byte(strings.Replace(askCode, `"code"`, `"code","allowed_tools":["other"]`, 1))); err == nil {
		t.Fatal("another tool was taken")
	}
}
