package coordlink

import (
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

var update = flag.Bool("update", false, "rewrite testdata/heartbeat_vector.json")

// The test vector is shared with the Coordinator's Python tests
// (src/core/tests/test_node_enrolment_go_vector.py), which check that
// node_enrolment.verify_heartbeat accepts a token the Go daemon signed.
type vector struct {
	SeedHex   string `json:"seed_hex"`
	PublicKey string `json:"public_key"`
	NodeKey   string `json:"node_key"`
	Audience  string `json:"audience"`
	Body      string `json:"body"`
	IAT       int64  `json:"iat"`
	Lifetime  int64  `json:"lifetime"`
	JTI       string `json:"jti"`
	Token     string `json:"token"`
}

func vectorKey() ed25519.PrivateKey {
	seed := make([]byte, ed25519.SeedSize)
	for i := range seed {
		seed[i] = byte(i)
	}
	return ed25519.NewKeyFromSeed(seed)
}

func TestHeartbeatTokenMatchesTheSharedVector(t *testing.T) {
	key := vectorKey()
	body := `{"gpu_count":1,"vram_total_mb":24576,"rpc_backends":["10.8.0.5:50052"],"draining":false}`
	tok := signToken(key, "nd-0123456789abcdef", "nettrades-coordinator", []byte(body), 1766000000, 60, "test-jti-0001")
	v := vector{
		SeedHex: hex.EncodeToString(key.Seed()), PublicKey: PublicKeyText(key.Public().(ed25519.PublicKey)),
		NodeKey: "nd-0123456789abcdef", Audience: "nettrades-coordinator", Body: body,
		IAT: 1766000000, Lifetime: 60, JTI: "test-jti-0001", Token: tok,
	}
	p := filepath.Join("testdata", "heartbeat_vector.json")
	if *update {
		b, _ := json.MarshalIndent(v, "", "  ")
		if err := os.WriteFile(p, append(b, '\n'), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatalf("%v (run go test -run Vector -update once)", err)
	}
	var want vector
	if err := json.Unmarshal(b, &want); err != nil {
		t.Fatal(err)
	}
	if want != v {
		t.Fatalf("the signed token changed:\n got %+v\nwant %+v", v, want)
	}
}

func TestHeartbeatTokenShape(t *testing.T) {
	key := vectorKey()
	body := []byte(`{"x":1}`)
	tok := signToken(key, "nd-aaaaaaaaaaaaaaaa", "nettrades-coordinator", body, 100, 60, "j1")
	parts := strings.Split(tok, ".")
	if len(parts) != 3 {
		t.Fatalf("not a compact JWS: %q", tok)
	}
	dec := func(s string) []byte {
		b, err := base64.RawURLEncoding.DecodeString(s)
		if err != nil {
			t.Fatal(err)
		}
		return b
	}
	if string(dec(parts[0])) != `{"alg":"EdDSA","typ":"JWT"}` {
		t.Fatalf("header = %s", dec(parts[0]))
	}
	var c map[string]any
	if err := json.Unmarshal(dec(parts[1]), &c); err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(body)
	if c["iss"] != "nd-aaaaaaaaaaaaaaaa" || c["aud"] != "nettrades-coordinator" || c["iat"] != float64(100) ||
		c["exp"] != float64(160) || c["jti"] != "j1" || c["bh"] != base64.RawURLEncoding.EncodeToString(sum[:]) {
		t.Fatalf("claims = %v", c)
	}
	if !ed25519.Verify(key.Public().(ed25519.PublicKey), []byte(parts[0]+"."+parts[1]), dec(parts[2])) {
		t.Fatal("bad signature")
	}
}

func TestCheckCoordinatorURL(t *testing.T) {
	ok := []string{
		"https://coordinator.example.com", "https://coordinator.example.com:8443/", "https://10.0.0.5",
		"http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000",
	}
	bad := []string{
		"", "coordinator", "ftp://x", "http://coordinator.example.com", "http://8.8.8.8:8000",
		"https://user:pass@x.example.com", "https://x.example.com/?a=1", "https://x.example.com/#f",
		"http://169.254.169.254", "https://x.example.com/path",
		// #192: plain http only to this computer; LAN and WireGuard addresses use TLS.
		"http://10.8.0.1:8000", "http://192.168.1.20:8000", "http://172.16.0.9", "http://[fd00::1]:8000",
	}
	for _, u := range ok {
		if _, err := CheckCoordinatorURL(u); err != nil {
			t.Errorf("%q should be allowed: %v", u, err)
		}
	}
	for _, u := range bad {
		if _, err := CheckCoordinatorURL(u); err == nil {
			t.Errorf("%q should be refused", u)
		}
	}
}

func TestEnrolSendsTheTokenAndPublicKeyAndKeepsTheAnswer(t *testing.T) {
	key := vectorKey()
	var got map[string]string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.Path != "/nodes/enrol" {
			http.Error(w, "no", 404)
			return
		}
		_ = json.NewDecoder(r.Body).Decode(&got)
		w.WriteHeader(201)
		io.WriteString(w, `{"node_key":"nd-0123456789abcdef","endpoint":"10.8.0.5","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
	}))
	defer srv.Close()
	e, err := Enrol(context.Background(), srv.URL, "enrol-token-1", "", "rig-1", key.Public().(ed25519.PublicKey))
	if err != nil {
		t.Fatal(err)
	}
	if got["token"] != "enrol-token-1" || got["hostname"] != "rig-1" || got["public_key"] != PublicKeyText(key.Public().(ed25519.PublicKey)) {
		t.Fatalf("request body = %v", got)
	}
	if e.NodeKey != "nd-0123456789abcdef" || e.Audience != "nettrades-coordinator" || e.HeartbeatTokenSeconds != 60 ||
		e.Endpoint != "10.8.0.5" || e.CoordinatorURL != srv.URL {
		t.Fatalf("enrolment = %+v", e)
	}
}

func TestEnrolRefusals(t *testing.T) {
	key := vectorKey()
	cases := map[string]http.HandlerFunc{
		"refused token": func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(401)
			io.WriteString(w, `{"detail":"enrolment token is invalid, used or expired"}`)
		},
		"bad node_key": func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(201)
			io.WriteString(w, `{"node_key":"../etc","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
		},
		"lifetime too long": func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(201)
			io.WriteString(w, `{"node_key":"nd-0123456789abcdef","audience":"nettrades-coordinator","heartbeat_token_seconds":3600}`)
		},
	}
	for name, h := range cases {
		t.Run(name, func(t *testing.T) {
			srv := httptest.NewServer(h)
			defer srv.Close()
			_, err := Enrol(context.Background(), srv.URL, "tok", "", "h", key.Public().(ed25519.PublicKey))
			if err == nil {
				t.Fatal("want an error")
			}
			if name == "refused token" && !strings.Contains(err.Error(), "invalid, used or expired") {
				t.Fatalf("the Coordinator's reason should be shown: %v", err)
			}
		})
	}
}

func TestEnrolmentStateRoundTripAndPermissions(t *testing.T) {
	p := filepath.Join(t.TempDir(), "coordinator.json")
	if _, err := LoadEnrolment(p); !errors.Is(err, ErrNotEnrolled) {
		t.Fatalf("missing file: want ErrNotEnrolled, got %v", err)
	}
	e := Enrolment{CoordinatorURL: "https://c.example.com", NodeKey: "nd-0123456789abcdef", Audience: "nettrades-coordinator",
		HeartbeatTokenSeconds: 60, Endpoint: "10.8.0.5", EnrolledAt: time.Unix(1766000000, 0).UTC(),
		CAPin: "sha256:" + strings.Repeat("0", 64)}
	if err := SaveEnrolment(p, e); err != nil {
		t.Fatal(err)
	}
	got, err := LoadEnrolment(p)
	if err != nil || got != e {
		t.Fatalf("round trip: %+v, %v", got, err)
	}
	if fi, _ := os.Stat(p); !isWindows && fi.Mode().Perm() != 0o600 {
		t.Fatalf("mode = %v, want 0600", fi.Mode().Perm())
	}
	if err := os.WriteFile(p, []byte(`{"coordinator_url":"http://8.8.8.8","node_key":"nd-0123456789abcdef"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := LoadEnrolment(p); err == nil {
		t.Fatal("a stored address that isn't allowed must be refused")
	}
}

func TestHeartbeaterSignsEachBeatAndTheCoordinatorCanCheckIt(t *testing.T) {
	key := vectorKey()
	var beats atomic.Int32
	var lastErr atomic.Value
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		tok := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		if err := verifyForTest(tok, body, key.Public().(ed25519.PublicKey), "nd-0123456789abcdef"); err != nil {
			lastErr.Store(err.Error())
			http.Error(w, err.Error(), 401)
			return
		}
		if r.URL.Path != "/nodes/heartbeat" || r.Header.Get("Content-Type") != "application/json" {
			lastErr.Store("bad request: " + r.URL.Path)
			http.Error(w, "bad", 400)
			return
		}
		beats.Add(1)
		io.WriteString(w, `{"status":"ok","node_id":"nd-0123456789abcdef"}`)
	}))
	defer srv.Close()
	h := &Heartbeater{
		Enrolment: Enrolment{CoordinatorURL: srv.URL, NodeKey: "nd-0123456789abcdef", Audience: "nettrades-coordinator", HeartbeatTokenSeconds: 60},
		Key:       key, Client: srv.Client(), Interval: 20 * time.Millisecond,
		Body: func(context.Context) Beat { return Beat{GPUCount: 1, VRAMTotalMB: 24576} },
	}
	ctx, cancel := context.WithTimeout(context.Background(), 300*time.Millisecond)
	defer cancel()
	h.Run(ctx)
	if v := lastErr.Load(); v != nil {
		t.Fatalf("the Coordinator refused a beat: %v", v)
	}
	if beats.Load() < 3 {
		t.Fatalf("want several beats, got %d", beats.Load())
	}
	if !h.Status().LastOK.After(time.Time{}) || h.Status().LastError != "" {
		t.Fatalf("status = %+v", h.Status())
	}
}

func TestHeartbeaterReportsARefusal(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(401)
		io.WriteString(w, `{"detail":"Unknown or revoked node"}`)
	}))
	defer srv.Close()
	h := &Heartbeater{
		Enrolment: Enrolment{CoordinatorURL: srv.URL, NodeKey: "nd-0123456789abcdef", Audience: "nettrades-coordinator", HeartbeatTokenSeconds: 60},
		Key:       vectorKey(), Client: srv.Client(), Interval: time.Hour,
		Body: func(context.Context) Beat { return Beat{} },
	}
	if err := h.Beat(context.Background()); err == nil || !strings.Contains(err.Error(), "revoked") {
		t.Fatalf("want the Coordinator's refusal, got %v", err)
	}
	if !strings.Contains(h.Status().LastError, "revoked") {
		t.Fatalf("status = %+v", h.Status())
	}
}

func TestBeatFromGPUs(t *testing.T) {
	b := BeatFromGPUs(gpuResultForTest())
	if b.GPUCount != 2 || b.VRAMTotalMB != 24576+8192 || len(b.PerGPUVRAMMB) != 2 || b.Temperature != 70 {
		t.Fatalf("beat = %+v", b)
	}
}
