package models

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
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

// testClient trusts the httptest certificate and allows only the listed
// loopback ports, so redirects to any other address are refused by the SAME
// dial-time guard mechanism production uses.
func testClient(ts *httptest.Server, allowedPorts ...string) *http.Client {
	pool := ts.Client().Transport.(*http.Transport).TLSClientConfig.RootCAs
	guard := func(addr string) error {
		_, port, _ := net.SplitHostPort(addr)
		for _, p := range allowedPorts {
			if p == port {
				return nil
			}
		}
		return GuardAddress(addr) // everything else: the production rule
	}
	return NewClientWithGuard(guard, &tls.Config{RootCAs: pool})
}

func portOf(ts *httptest.Server) string {
	_, p, _ := net.SplitHostPort(strings.TrimPrefix(ts.URL, "https://"))
	return p
}

func waitJob(t *testing.T, d *Downloader, id string) Job {
	t.Helper()
	for i := 0; i < 1000; i++ {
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

func sum(s string) string { h := sha256.Sum256([]byte(s)); return hex.EncodeToString(h[:]) }

func assertEmpty(t *testing.T, dir string) {
	t.Helper()
	if ents, _ := os.ReadDir(dir); len(ents) != 0 {
		t.Errorf("a failed download must leave nothing behind: %v", ents)
	}
}

func TestDownloadSuccessWithChecksum(t *testing.T) {
	body := strings.Repeat("GGUF", 1000)
	ts := serve(body)
	defer ts.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = testClient(ts, portOf(ts))
	j, err := d.Start(context.Background(), Request{URL: ts.URL + "/m", Filename: "m.gguf", SHA256: strings.ToUpper(sum(body))})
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

func TestSHA256RequiredUnlessExplicitlyAllowed(t *testing.T) {
	ts := serve("hello")
	defer ts.Close()
	d := NewDownloader(t.TempDir())
	d.Client = testClient(ts, portOf(ts))
	if _, err := d.Start(context.Background(), Request{URL: ts.URL, Filename: "m.gguf"}); err == nil || !strings.Contains(err.Error(), "sha256 is required") {
		t.Fatalf("missing sha256 must be refused, got %v", err)
	}
	j, err := d.Start(context.Background(), Request{URL: ts.URL, Filename: "m.gguf", AllowUnverified: true})
	if err != nil {
		t.Fatal(err)
	}
	if j = waitJob(t, d, j.ID); j.State != StateDone {
		t.Fatalf("explicitly unverified download should work: %+v", j)
	}
}

func TestChecksumMismatchDeletesPart(t *testing.T) {
	ts := serve("hello")
	defer ts.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = testClient(ts, portOf(ts))
	j, _ := d.Start(context.Background(), Request{URL: ts.URL, Filename: "m.gguf", SHA256: strings.Repeat("0", 64)})
	j = waitJob(t, d, j.ID)
	if j.State != StateFailed || !strings.Contains(j.Error, "sha256 mismatch") {
		t.Fatalf("%+v", j)
	}
	assertEmpty(t, dir)
}

func TestSizeCapAborts(t *testing.T) {
	ts := serve(strings.Repeat("x", 5000))
	defer ts.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = testClient(ts, portOf(ts))
	d.MaxBytes = 1000
	j, _ := d.Start(context.Background(), Request{URL: ts.URL, Filename: "m.gguf", AllowUnverified: true})
	if j = waitJob(t, d, j.ID); j.State != StateFailed || !strings.Contains(j.Error, "limit") {
		t.Fatalf("%+v", j)
	}
	assertEmpty(t, dir)
}

func TestSizeCapWithoutContentLength(t *testing.T) {
	ts := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		f := w.(http.Flusher)
		for i := 0; i < 50; i++ { // chunked: no Content-Length
			w.Write([]byte(strings.Repeat("y", 100)))
			f.Flush()
		}
	}))
	defer ts.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = testClient(ts, portOf(ts))
	d.MaxBytes = 1000
	j, _ := d.Start(context.Background(), Request{URL: ts.URL, Filename: "m.gguf", AllowUnverified: true})
	if j = waitJob(t, d, j.ID); j.State != StateFailed {
		t.Fatalf("%+v", j)
	}
	assertEmpty(t, dir)
}

func TestHTTPErrorStatusLeavesNothing(t *testing.T) {
	ts := httptest.NewTLSServer(http.NotFoundHandler())
	defer ts.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = testClient(ts, portOf(ts))
	j, _ := d.Start(context.Background(), Request{URL: ts.URL, Filename: "m.gguf", AllowUnverified: true})
	if j = waitJob(t, d, j.ID); j.State != StateFailed {
		t.Fatalf("%+v", j)
	}
	assertEmpty(t, dir)
}

func TestCancelledDownloadLeavesNothing(t *testing.T) {
	block := make(chan struct{})
	ts := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", "100000")
		w.Write([]byte("partial"))
		w.(http.Flusher).Flush()
		select {
		case <-block:
		case <-r.Context().Done():
		}
	}))
	defer ts.Close()
	defer close(block)
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = testClient(ts, portOf(ts))
	ctx, cancel := context.WithCancel(context.Background())
	j, _ := d.Start(ctx, Request{URL: ts.URL, Filename: "m.gguf", AllowUnverified: true})
	time.Sleep(100 * time.Millisecond)
	cancel()
	if !d.WaitTimeout(5 * time.Second) {
		t.Fatal("download did not stop after cancel")
	}
	if j, _ = d.Get(j.ID); j.State != StateFailed {
		t.Fatalf("%+v", j)
	}
	assertEmpty(t, dir)
}

func TestRedirectToLoopbackIsRefused(t *testing.T) {
	inner := serve("secret from 127.0.0.1")
	defer inner.Close()
	outer := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, inner.URL+"/admin", http.StatusFound)
	}))
	defer outer.Close()
	dir := t.TempDir()
	d := NewDownloader(dir)
	d.Client = testClient(outer, portOf(outer)) // only the outer server is "public"
	j, _ := d.Start(context.Background(), Request{URL: outer.URL, Filename: "m.gguf", AllowUnverified: true})
	j = waitJob(t, d, j.ID)
	if j.State != StateFailed || !strings.Contains(j.Error, "refusing to connect to 127.0.0.1") {
		t.Fatalf("redirect into loopback must be refused at dial time: %+v", j)
	}
	assertEmpty(t, dir)
}

func TestRedirectToHTTPIsRefused(t *testing.T) {
	outer := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "http://example.com/m.gguf", http.StatusFound)
	}))
	defer outer.Close()
	d := NewDownloader(t.TempDir())
	d.Client = testClient(outer, portOf(outer))
	j, _ := d.Start(context.Background(), Request{URL: outer.URL, Filename: "m.gguf", AllowUnverified: true})
	if j = waitJob(t, d, j.ID); j.State != StateFailed || !strings.Contains(j.Error, "non-https") {
		t.Fatalf("%+v", j)
	}
}

func TestProductionClientRefusesPrivateTargets(t *testing.T) {
	ts := serve("x") // listens on 127.0.0.1
	defer ts.Close()
	// IPv6 loopback (::1) is asserted directly in TestGuardAddressRanges: on
	// hosts without IPv6 the socket() call fails before the dial guard runs,
	// so an end-to-end case for it would test the host, not the guard.
	for _, u := range []string{ts.URL, "https://10.1.2.3/m", "https://169.254.169.254/latest/meta-data", "https://[::ffff:192.168.1.1]/m"} {
		d := NewDownloader(t.TempDir()) // real client, real dialer
		j, err := d.Start(context.Background(), Request{URL: u, Filename: "m.gguf", AllowUnverified: true})
		if err != nil {
			t.Fatal(err)
		}
		if j = waitJob(t, d, j.ID); j.State != StateFailed || !strings.Contains(j.Error, "refusing to connect") {
			t.Errorf("%s: SSRF guard did not fire: %+v", u, j)
		}
	}
}

func TestGuardAddressRanges(t *testing.T) {
	forbidden := []string{"127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0",
		"100.64.0.1", "198.18.0.1", "255.255.255.255", "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:10.0.0.1", "::"}
	for _, ip := range forbidden {
		if err := GuardAddress(net.JoinHostPort(ip, "443")); err == nil {
			t.Errorf("%s must be refused", ip)
		}
	}
	for _, ip := range []string{"93.184.216.34", "2606:4700::1111"} {
		if err := GuardAddress(net.JoinHostPort(ip, "443")); err != nil {
			t.Errorf("%s must be allowed: %v", ip, err)
		}
	}
}

func TestStartValidation(t *testing.T) {
	dir := t.TempDir()
	os.WriteFile(filepath.Join(dir, "have.gguf"), []byte("x"), 0o644)
	d := NewDownloader(dir)
	ok := strings.Repeat("a", 64)
	cases := map[string]Request{
		"http":             {URL: "http://h/x", Filename: "m.gguf", SHA256: ok},
		"file scheme":      {URL: "file:///etc/passwd", Filename: "m.gguf", SHA256: ok},
		"credentials":      {URL: "https://u:p@h/x", Filename: "m.gguf", SHA256: ok},
		"no host":          {URL: "https:///x", Filename: "m.gguf", SHA256: ok},
		"dotdot":           {URL: "https://h/x", Filename: "../m.gguf", SHA256: ok},
		"slash":            {URL: "https://h/x", Filename: "a/m.gguf", SHA256: ok},
		"backslash":        {URL: "https://h/x", Filename: `a\m.gguf`, SHA256: ok},
		"absolute":         {URL: "https://h/x", Filename: "/etc/m.gguf", SHA256: ok},
		"windows absolute": {URL: "https://h/x", Filename: `C:\m.gguf`, SHA256: ok},
		"wrong ext":        {URL: "https://h/x", Filename: "m.exe", SHA256: ok},
		"reserved name":    {URL: "https://h/x", Filename: "NUL.gguf", SHA256: ok},
		"bad sha":          {URL: "https://h/x", Filename: "m.gguf", SHA256: "abc"},
		"no sha":           {URL: "https://h/x", Filename: "m.gguf"},
		"already exists":   {URL: "https://h/x", Filename: "have.gguf", SHA256: ok},
	}
	for name, c := range cases {
		if _, err := d.Start(context.Background(), c); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}

func TestDuplicateRunningDownloadRefused(t *testing.T) {
	block := make(chan struct{})
	ts := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case <-block:
		case <-r.Context().Done():
		}
	}))
	defer ts.Close()
	d := NewDownloader(t.TempDir())
	d.Client = testClient(ts, portOf(ts))
	ctx, cancel := context.WithCancel(context.Background())
	j, err := d.Start(ctx, Request{URL: ts.URL, Filename: "m.gguf", AllowUnverified: true})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := d.Start(ctx, Request{URL: ts.URL, Filename: "M.GGUF", AllowUnverified: true}); err == nil {
		t.Error("a second download of the same file (any case) must be refused")
	}
	cancel()
	close(block)
	waitJob(t, d, j.ID)
}
