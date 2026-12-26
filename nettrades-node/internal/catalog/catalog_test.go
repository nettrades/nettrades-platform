package catalog

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

const list = "../../../launcher/" + File

func load(t *testing.T) []Model {
	t.Helper()
	l, err := Load(list)
	if err != nil || len(l) < 5 {
		t.Fatalf("Load: %d models, %v", len(l), err)
	}
	return l
}

// The same computers and models as launcher/test/first-run.test.js: the
// Launcher and the NODE program must recommend the same.
func TestRecommendIsTheLaunchersChoice(t *testing.T) {
	b, err := os.ReadFile("testdata/choices.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Computer string     `json:"computer"`
		RAMGB    uint64     `json:"ram_gb"`
		GPUs     gpu.Result `json:"gpus"`
		Model    string     `json:"model"`
		Fits     bool       `json:"fits"`
	}
	if err := json.Unmarshal(b, &cases); err != nil || len(cases) < 10 {
		t.Fatalf("%d cases, %v", len(cases), err)
	}
	for _, c := range cases {
		m, why, ok := Recommend(load(t), c.GPUs, c.RAMGB*gib, -1)
		if m.Short != c.Model || ok != c.Fits || why == "" {
			t.Errorf("%s: %s, %v (%s); want %s, %v", c.Computer, m.Short, ok, why, c.Model, c.Fits)
		}
	}
}

func TestRecommendLooksAtTheDrive(t *testing.T) {
	card := gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", VRAMTotalMiB: 12288, VRAMFreeMiB: 12288}}}
	m, _, ok := Recommend(load(t), card, 32*gib, 5*gib)
	if !ok || m.Size+diskKept > 5*gib {
		t.Errorf("5 GB free: %s, %v", m.Short, ok)
	}
	if _, why, ok := Recommend(load(t), card, 32*gib, gib); ok || !strings.Contains(why, "too little room") {
		t.Errorf("1 GB free: %v, %s", ok, why)
	}
}

func TestFindAndURL(t *testing.T) {
	l := load(t)
	for _, name := range []string{"qwen3.5-4b", "Qwen3.5 4B", "qwen3.5-4b-q4_k_m.gguf"} {
		if m, ok := Find(l, name); !ok || m.Short != "qwen3.5-4b" {
			t.Errorf("Find(%q) = %q, %v", name, m.Short, ok)
		}
	}
	if _, ok := Find(l, "qwen"); ok {
		t.Error("a part of a name must not pick a model")
	}
	m, _ := Find(l, "qwen3.5-4b")
	if u, err := m.URL("modelscope"); err != nil || !strings.HasPrefix(u, "https://www.modelscope.cn/models/unsloth/") {
		t.Errorf("URL = %q, %v", u, err)
	}
	if _, err := m.URL("elsewhere"); err == nil {
		t.Error("an unknown site must be refused")
	}
}

func TestLoadRefusesAnEntryThatIsNotComplete(t *testing.T) {
	b, err := os.ReadFile(list)
	if err != nil {
		t.Fatal(err)
	}
	for _, change := range [][2]string{
		{`"sha256": "`, `"sha256": "x`},
		{`"filename": "`, `"filename": "../`},
		{`"huggingface": "`, `"huggingface": "main`},
	} {
		p := filepath.Join(t.TempDir(), File)
		if err := os.WriteFile(p, []byte(strings.Replace(string(b), change[0], change[1], 1)), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := Load(p); err == nil {
			t.Errorf("%s: loaded", change[1])
		}
	}
}
