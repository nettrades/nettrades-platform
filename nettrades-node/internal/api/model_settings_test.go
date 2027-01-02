package api

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/modelset"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

// #296: the settings of one model over the API. t.gguf of the stand-in has a
// context of 32,768 tokens of its own.
func TestTheSettingsOfAModel(t *testing.T) {
	db, err := store.Open(t.Context(), filepath.Join(t.TempDir(), "node.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	fe := &fakeEngine{cur: "t.gguf"}
	ts := httptest.NewServer(New(Deps{Token: tok, Version: "t", Engine: fe, Downloads: &fakeDL{}, ModelSettings: &modelset.Store{DB: db}}))
	t.Cleanup(ts.Close)
	ask := func(method, path, body string) (int, string) {
		t.Helper()
		req, _ := http.NewRequest(method, ts.URL+path, strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+tok)
		res, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer res.Body.Close()
		b := new(strings.Builder)
		if _, err := io.Copy(b, res.Body); err != nil {
			t.Fatal(err)
		}
		return res.StatusCode, strings.TrimSpace(b.String())
	}
	const url = "/v1/model-settings/t.gguf"

	code, got := ask("GET", url, "")
	want := `{"context":{"min":4096,"max":32768},"loaded":true,"model":"t.gguf","settings":{"context_length":null,"graphics_card":"","temperature":null}}`
	if code != 200 || got != want {
		t.Fatalf("%d %s\nwant %s", code, got, want)
	}
	code, got = ask("PUT", url, `{"context_length":8192,"graphics_card":"off","temperature":0}`)
	if code != 200 || !strings.Contains(got, `"settings":{"context_length":8192,"graphics_card":"off","temperature":0}`) {
		t.Fatalf("%d %s", code, got)
	}
	if fe.unloads != 0 {
		t.Fatal("saving stops nothing")
	}
	// Editors read how much they can send.
	if _, got = ask("GET", "/v1/models", ""); !strings.Contains(got, `"context_length":8192`) || strings.Contains(got, "32768") {
		t.Fatalf("the list says another context: %s", got)
	}

	// What is refused says why, and changes nothing.
	for body, why := range map[string]string{
		`{"context_length":1000}`:      "from 4096 to 32768 tokens",
		`{"context_length":99999}`:     "from 4096 to 32768 tokens",
		`{"temperature":3}`:            "from 0 to 2",
		`{"graphics_card":"99"}`:       "graphics_card",
		`{"contextlength":8192}`:       "unknown field",
		`{"temperature":1} {"more":1}`: "one JSON object",
	} {
		if code, got := ask("PUT", url, body); code != 400 || !strings.Contains(got, why) {
			t.Errorf("%s: %d %s", body, code, got)
		}
	}
	if _, got = ask("GET", url, ""); !strings.Contains(got, `"context_length":8192`) {
		t.Fatalf("it was changed: %s", got)
	}
	for _, path := range []string{"/v1/model-settings/none.gguf", "/v1/model-settings/..%2Fnode.db"} {
		if code, got := ask("GET", path, ""); code != 404 {
			t.Errorf("%s: %d %s", path, code, got)
		}
	}

	// A model that is deleted and downloaded again starts afresh.
	if code, got := ask("DELETE", "/v1/models/t.gguf", ""); code != 200 {
		t.Fatalf("%d %s", code, got)
	}
	if _, got = ask("GET", url, ""); !strings.Contains(got, `"context_length":null`) {
		t.Fatalf("%s", got)
	}
}

// brokenSettings is a database that doesn't answer.
type brokenSettings struct{}

var errDisk = errors.New("the disk says no")

func (brokenSettings) Get(context.Context, string) (modelset.Settings, error) {
	return modelset.Settings{}, errDisk
}
func (brokenSettings) Put(context.Context, string, modelset.Settings) error { return errDisk }
func (brokenSettings) Forget(context.Context, string) error                 { return errDisk }

func TestSettingsThatCantBeSavedSaySo(t *testing.T) {
	for name, c := range map[string]struct {
		settings ModelSettings
		code     int
		says     string
	}{
		"no settings": {nil, 501, "have no settings"},
		"no database": {&modelset.Store{}, 503, "can't be saved"},
		"broken":      {brokenSettings{}, 500, "weren't saved"},
	} {
		h := New(Deps{Token: tok, Version: "t", Engine: &fakeEngine{}, Downloads: &fakeDL{}, ModelSettings: c.settings})
		req := httptest.NewRequest("PUT", "http://127.0.0.1/v1/model-settings/a.gguf", strings.NewReader(`{"temperature":1}`))
		req.Header.Set("Authorization", "Bearer "+tok)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		if w.Code != c.code || !strings.Contains(w.Body.String(), c.says) {
			t.Errorf("%s: %d %s", name, w.Code, w.Body)
		}
	}
}
