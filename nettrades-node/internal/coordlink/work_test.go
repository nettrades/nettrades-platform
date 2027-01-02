package coordlink

import (
	"context"
	"crypto/ed25519"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestAQuestionAndItsAnswerUseOneConnection(t *testing.T) {
	pub, key, _ := ed25519.GenerateKey(nil)
	digest := strings.Repeat("a", 64)
	status, from := 200, map[string]bool{}
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		from[r.RemoteAddr] = true
		body, _ := io.ReadAll(r.Body)
		switch r.URL.Path {
		case "/nodes/work":
			token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
			if err := verifyForTest(token, body, pub, "nd-0123456789abcdef"); err != nil || string(body) != `{"sha256":"`+digest+`"}` {
				t.Errorf("%s: %v", body, err)
			}
			w.WriteHeader(status)
			if status == 200 {
				io.WriteString(w, `{"job":"j1","request":{"model":"M","messages":[]}}`)
			}
		case "/nodes/work/answer":
			if r.Header.Get("X-NETTRADES-Job") != "j1" || string(body) != "frames" {
				t.Errorf("%s %s", r.Header, body)
			}
			w.WriteHeader(status)
		}
	}))
	defer ts.Close()
	w, err := NewWork(Enrolment{CoordinatorURL: ts.URL, NodeKey: "nd-0123456789abcdef", Audience: Audience, HeartbeatTokenSeconds: 60}, key)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	for range 3 {
		status = 200
		q, err := w.Next(ctx, digest, 0)
		if err != nil || q.Job != "j1" || string(q.Request) != `{"model":"M","messages":[]}` {
			t.Fatalf("%+v %v", q, err)
		}
		status = 204
		if err := w.Answer(ctx, q.Job, io.NopCloser(strings.NewReader("frames"))); err != nil {
			t.Fatal(err)
		}
	}
	if len(from) != 1 {
		t.Errorf("%d connections: the answer has to reach the same replica", len(from))
	}
	if q, err := w.Next(ctx, digest, 0); q != nil || err != nil {
		t.Errorf("no question: %v %v", q, err)
	}
	for code, want := range map[int]error{403: ErrNotAsked, 409: ErrNotOurs} {
		status = code
		if _, err := w.Next(ctx, digest, 0); !errors.Is(err, want) {
			t.Errorf("%d: %v", code, err)
		}
	}
	status = 410
	if err := w.Answer(ctx, "j1", strings.NewReader("frames")); !errors.Is(err, ErrNobodyWaits) {
		t.Error(err)
	}
	status = 500
	if _, err := w.Next(ctx, digest, 0); err == nil {
		t.Error("HTTP 500 is no answer")
	}
}

func TestAnHTTPSCoordinatorNeedsItsAuthorityForWorkToo(t *testing.T) {
	_, key, _ := ed25519.GenerateKey(nil)
	if _, err := NewWork(Enrolment{CoordinatorURL: "https://10.0.0.1:8443"}, key); err == nil {
		t.Fatal("made without the authority")
	}
}
