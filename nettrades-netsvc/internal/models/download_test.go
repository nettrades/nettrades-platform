package models

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func tlsClient(ts *httptest.Server) *http.Client { return ts.Client() }

func waitJob(t *testing.T, d *Downloader, id string) Job {
	t.Helper()
	for i := 0; i < 500; i++ {
		j, _ := d.Get(id)
		if j.State != StateRunning {
			return j
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatal("download did not finish")
	return Job{}
}

func serve(payload string) *httptest.Server {
	return httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Write([]byte(payload))
	}))
}

func TestDownloadSuccessWithChecksum(t *testing.T) {
	ts := serve(strings.Repeat("GGUF", 1000))
	defer ts.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = tlsClient(ts) // test-only: trusts the httptest cert, allows loopback
	sum := sha256.Sum256([]byte(strings.Repeat("GGUF", 1000)))
	j, err := d.Start(context.Background(), ts.URL+"/m", "m.gguf", hex.EncodeToString(sum[:]))
	if err != nil {
		t.Fatal(err)
	}
	if j = waitJob(t, d, j.ID); j.State != StateDone || j.Downloaded != 4000 {
		t.Fatalf("%+v", j)
	}
	if fi, err := os.Stat(filepath.Join(dir, "m.gguf")); err != nil || fi.Size() != 4000 {
		t.Errorf("final file: %v", err)
	}
	if _, err := os.Stat(filepath.Join(dir, "m.gguf.part")); err == nil {
		t.Error(".part must be gone")
	}
}

func TestChecksumMismatchLeavesNothing(t *testing.T) {
	ts := serve("hello")
	defer ts.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = tlsClient(ts)
	j, _ := d.Start(context.Background(), ts.URL, "m.gguf", strings.Repeat("0", 64))
	j = waitJob(t, d, j.ID)
	if j.State != StateFailed || !strings.Contains(j.Error, "sha256 mismatch") {
		t.Fatalf("%+v", j)
	}
	if ents, _ := os.ReadDir(dir); len(ents) != 0 {
		t.Errorf("a failed download must leave no file behind: %v", ents)
	}
}

func TestSizeLimitEnforced(t *testing.T) {
	ts := serve(strings.Repeat("x", 5000))
	defer ts.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = tlsClient(ts)
	d.MaxBytes = 1000
	j, _ := d.Start(context.Background(), ts.URL, "m.gguf", "")
	if j = waitJob(t, d, j.ID); j.State != StateFailed || !strings.Contains(j.Error, "limit") {
		t.Fatalf("%+v", j)
	}
	if ents, _ := os.ReadDir(dir); len(ents) != 0 {
		t.Errorf("leftovers: %v", ents)
	}
}

func TestHTTPErrorStatusFails(t *testing.T) {
	ts := httptest.NewTLSServer(http.NotFoundHandler())
	defer ts.Close()
	d := NewDownloader(t.TempDir())
	d.Client = tlsClient(ts)
	j, _ := d.Start(context.Background(), ts.URL, "m.gguf", "")
	if j = waitJob(t, d, j.ID); j.State != StateFailed {
		t.Fatalf("%+v", j)
	}
}

func TestStartValidation(t *testing.T) {
	dir := t.TempDir()
	os.WriteFile(filepath.Join(dir, "have.gguf"), []byte("x"), 0o644)
	d := NewDownloader(dir)
	cases := map[string][3]string{
		"http":           {"http://h/x", "m.gguf", ""},
		"file scheme":    {"file:///etc/passwd", "m.gguf", ""},
		"credentials":    {"https://u:p@h/x", "m.gguf", ""},
		"no host":        {"https:///x", "m.gguf", ""},
		"path in name":   {"https://h/x", "../m.gguf", ""},
		"wrong ext":      {"https://h/x", "m.exe", ""},
		"bad sha":        {"https://h/x", "m.gguf", "abc"},
		"already exists": {"https://h/x", "have.gguf", ""},
	}
	for name, c := range cases {
		if _, err := d.Start(context.Background(), c[0], c[1], c[2]); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}

func TestProductionClientRefusesLoopbackAndPrivate(t *testing.T) {
	ts := serve("x") // listens on 127.0.0.1
	defer ts.Close()
	d := NewDownloader(t.TempDir()) // real client, real dialer
	j, err := d.Start(context.Background(), ts.URL, "m.gguf", "")
	if err != nil {
		t.Fatal(err)
	}
	if j = waitJob(t, d, j.ID); j.State != StateFailed || !strings.Contains(j.Error, "refusing to connect") {
		t.Fatalf("SSRF guard did not fire: %+v", j)
	}
	for _, s := range []string{"127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0", "::1", "fe80::1", "fc00::1"} {
		if !forbiddenIP(net.ParseIP(s)) {
			t.Errorf("%s must be forbidden", s)
		}
	}
	if forbiddenIP(net.ParseIP("93.184.216.34")) {
		t.Error("public address must be allowed")
	}
}

func TestDuplicateRunningDownloadRefused(t *testing.T) {
	block := make(chan struct{})
	ts := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { <-block }))
	defer ts.Close()
	d := NewDownloader(t.TempDir())
	d.Client = tlsClient(ts)
	ctx, cancel := context.WithCancel(context.Background())
	j, err := d.Start(ctx, ts.URL, "m.gguf", "")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := d.Start(ctx, ts.URL, "m.gguf", ""); err == nil {
		t.Error("second concurrent download of the same file must be refused")
	}
	cancel()
	close(block)
	waitJob(t, d, j.ID)
}
