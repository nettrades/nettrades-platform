package coordlink

import (
	"context"
	"crypto/ed25519"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestModelsAreAskedForWithASignedRequest(t *testing.T) {
	pub, key, _ := ed25519.GenerateKey(nil)
	digest := strings.Repeat("a", 64)
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		if err := verifyForTest(token, body, pub, "nd-0123456789abcdef"); err != nil || r.Method != "POST" {
			t.Errorf("%s %s: %v", r.Method, r.URL.Path, err)
		}
		switch r.URL.Path {
		case "/nodes/models":
			if string(body) != "{}" {
				t.Errorf("list: %s", body)
			}
			io.WriteString(w, `{"models":[{"sha256":"`+digest+`","filename":"x.gguf","name":"X","quant":"Q4","licence":"MIT","size_bytes":7}]}`)
		case "/nodes/models/file":
			var asked map[string]any
			json.Unmarshal(body, &asked)
			if len(asked) != 2 || asked["sha256"] != digest || asked["start"] != 3.0 {
				t.Errorf("file: %s", body)
			}
			w.WriteHeader(http.StatusPartialContent)
			io.WriteString(w, "rest")
		default:
			t.Errorf("unexpected %s", r.URL.Path)
		}
	}))
	defer ts.Close()
	m, err := NewModels(Enrolment{CoordinatorURL: ts.URL, NodeKey: "nd-0123456789abcdef", Audience: Audience, HeartbeatTokenSeconds: 60}, key)
	if err != nil {
		t.Fatal(err)
	}
	list, err := m.List(context.Background())
	if want := (Model{digest, "x.gguf", "X", "Q4", "MIT", 7}); err != nil || len(list) != 1 || list[0] != want {
		t.Fatalf("%+v %v", list, err)
	}
	resp, err := m.File(context.Background(), digest, 3)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if b, _ := io.ReadAll(resp.Body); resp.StatusCode != 206 || string(b) != "rest" {
		t.Fatalf("%d %s", resp.StatusCode, b)
	}
}

func TestAnHTTPSCoordinatorNeedsItsAuthorityForModelsToo(t *testing.T) {
	_, key, _ := ed25519.GenerateKey(nil)
	if _, err := NewModels(Enrolment{CoordinatorURL: "https://10.0.0.1:8443"}, key); err == nil {
		t.Fatal("made without the authority")
	}
}

func TestAListThatDoesNotComeSaysWhy(t *testing.T) {
	_, key, _ := ed25519.GenerateKey(nil)
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		http.Error(w, `{"detail":"Unknown or revoked node"}`, http.StatusUnauthorized)
	}))
	defer ts.Close()
	m, _ := NewModels(Enrolment{CoordinatorURL: ts.URL}, key)
	if _, err := m.List(context.Background()); err == nil || !strings.Contains(err.Error(), "Unknown or revoked node") {
		t.Fatalf("%v", err)
	}
}
