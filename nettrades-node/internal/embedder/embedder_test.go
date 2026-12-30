package embedder

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
)

// The test's own program is the engine too.
func TestMain(m *testing.M) {
	if os.Getenv("NT_TEST_ENGINE") == "1" {
		anEngine()
		return
	}
	os.Exit(m.Run())
}

// anEngine answers as llama-server does: it refuses a text that is too long.
func anEngine() {
	arg := func(name string) string { return os.Args[slices.Index(os.Args, name)+1] }
	key, _ := os.ReadFile(arg("--api-key-file"))
	http.HandleFunc("/health", func(http.ResponseWriter, *http.Request) {})
	http.HandleFunc("/v1/embeddings", func(w http.ResponseWriter, r *http.Request) {
		var b struct{ Input []string }
		_ = json.NewDecoder(r.Body).Decode(&b)
		if r.Header.Get("Authorization") != "Bearer "+strings.TrimSpace(string(key)) {
			w.WriteHeader(401)
			return
		}
		type row struct {
			Index     int       `json:"index"`
			Embedding []float32 `json:"embedding"`
		}
		rows := []row{}
		for i, text := range b.Input {
			if len([]rune(text)) > 1000 {
				w.WriteHeader(400)
				return
			}
			v := make([]float32, 768)
			v[0], v[700] = float32(len(text)), 9
			if strings.HasPrefix(text, "task: search result | query: ") {
				v[1] = 3
			}
			rows = append([]row{{i, v}}, rows...) // not in their order
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"data": rows})
	})
	_ = http.ListenAndServe("127.0.0.1:"+arg("--port"), nil)
}

type noDownloads struct {
	asked   []models.Request
	jobs    []models.Job
	removed int
}

func (d *noDownloads) Start(_ context.Context, r models.Request) (models.Job, error) {
	d.asked = append(d.asked, r)
	d.jobs = []models.Job{{ID: "1", Filename: r.Filename, State: models.StateRunning, Downloaded: 5}}
	return d.jobs[0], nil
}
func (d *noDownloads) List() []models.Job { return d.jobs }
func (d *noDownloads) Remove(context.Context, string) error {
	d.jobs = nil
	d.removed++
	return nil
}

func anEmbedder(t *testing.T, d Downloads, free uint64) (*Embedder, string) {
	t.Helper()
	dir := t.TempDir()
	cfg := engine.Config{ServerBin: os.Args[0], ModelsDir: dir, RunDir: t.TempDir(), ReadyWithin: 20 * time.Second, Logf: t.Logf}
	cfg.Super.Prepare = func(cmd *exec.Cmd) { cmd.Env = append(os.Environ(), "NT_TEST_ENGINE=1") }
	e := New(cfg, d, func() uint64 { return free })
	t.Cleanup(func() { _ = e.Close(context.Background()) })
	return e, filepath.Join(dir, file)
}

func TestVectors(t *testing.T) {
	e, path := anEmbedder(t, &noDownloads{}, 0)
	if _, err := e.Question(t.Context(), "x"); !errors.Is(err, ErrUnavailable) {
		t.Fatal("without the model:", err)
	}
	if err := os.WriteFile(path, []byte("GGUF"), 0o600); err != nil {
		t.Fatal(err)
	}
	long := strings.Repeat("租", 5000)
	got, err := e.Passages(t.Context(), []string{"Notice", "", ""}, []string{"Three months.", "Soup.", long})
	if err != nil || len(got) != 3 {
		t.Fatal(got, err)
	}
	for i, v := range got {
		sum := 0.0
		for _, x := range v {
			sum += float64(x) * float64(x)
		}
		if len(v) != Size || math.Abs(sum-1) > 1e-5 {
			t.Errorf("%d: %d numbers, length %f", i, len(v), sum)
		}
	}
	q, err := e.Question(t.Context(), "How long?")
	if err != nil || q[1] == 0 {
		t.Fatal(q, err)
	}
	// It ends when nobody has used it, and not before.
	done := e.begin()
	if e.rest(); e.eng.Current() == "" {
		t.Error("it ended while it was used")
	}
	done()
	if e.rest(); e.eng.Current() != "" {
		t.Error("it is still there")
	}
}

func TestTooLittleMemory(t *testing.T) {
	e, path := anEmbedder(t, &noDownloads{}, needs-1)
	if err := os.WriteFile(path, []byte("GGUF"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := e.Question(t.Context(), "x"); !errors.Is(err, ErrUnavailable) || !strings.Contains(err.Error(), "memory") {
		t.Fatal(err)
	}
}

func TestGettingAndRemovingTheModel(t *testing.T) {
	d := &noDownloads{}
	e, path := anEmbedder(t, d, 0)
	if err := e.Get(t.Context(), "https://example.org"); !errors.Is(err, ErrSite) || e.Status().State != StateAbsent {
		t.Fatal(err)
	}
	for range 2 { // the second time it is on its way already
		if err := e.Get(t.Context(), "modelscope"); err != nil {
			t.Fatal(err)
		}
	}
	if len(d.asked) != 1 || d.asked[0].SHA256 != digest || !strings.HasPrefix(d.asked[0].URL, "https://www.modelscope.cn/") || e.Status().State != StateDownloading {
		t.Fatalf("%+v %+v", d.asked, e.Status())
	}
	if err := os.WriteFile(path, []byte("GGUF"), 0o600); err != nil {
		t.Fatal(err)
	}
	if e.Status().State != StateReady {
		t.Fatal(e.Status())
	}
	if err := e.Remove(t.Context()); err != nil || e.Ready() || d.removed != 1 {
		t.Fatal(err, d.removed)
	}
}

// The version of the model is the Coordinator's: vectors of two can't be compared.
func TestTheSameModelAsTheCoordinator(t *testing.T) {
	f, err := os.Open("../../../scripts/download-model.sh")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	b, err := io.ReadAll(f)
	if err != nil {
		t.Fatal(err)
	}
	parts := strings.Split(Sites["huggingface"], "/")
	other := strings.Split(Sites["modelscope"], "/")
	want := fmt.Sprintf("embeddinggemma-2|ggml-org/embeddinggemma-2-GGUF|%s|%s|%s|%s|", file, parts[6], other[7], digest)
	if !strings.Contains(string(b), want) {
		t.Fatal("scripts/download-model.sh doesn't have ", want)
	}
}
