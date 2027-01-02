package api

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// #173: the Launcher says how long nobody touched anything. Nothing comes back.
func TestTheLauncherReportsTheIdleTime(t *testing.T) {
	var idle time.Duration
	var pid int
	s := &Server{d: Deps{Idle: func(d time.Duration, p int) { idle, pid = d, p }}}
	put := func(body string) (int, string) {
		w := httptest.NewRecorder()
		s.putIdle(w, httptest.NewRequest("PUT", "/v1/idle", strings.NewReader(body)))
		return w.Code, w.Body.String()
	}
	if code, out := put(`{"seconds": 900, "pid": 42}`); code != http.StatusNoContent || out != "" || idle != 15*time.Minute || pid != 42 {
		t.Errorf("%d %q: %v from %d", code, out, idle, pid)
	}
	if code, _ := put(`{"seconds": 9000000000000, "pid": 42}`); code != http.StatusNoContent || idle != 24*time.Hour {
		t.Errorf("for ever: %d, %v", code, idle)
	}
	for _, bad := range []string{``, `{}`, `{"seconds": -1, "pid": 42}`, `{"seconds": 9}`, `{"seconds": "9", "pid": 42}`} {
		if code, _ := put(bad); code != http.StatusBadRequest {
			t.Errorf("%s: %d", bad, code)
		}
	}
	s.d.Idle = nil
	if code, _ := put(`{"seconds": 9, "pid": 42}`); code != http.StatusNoContent {
		t.Errorf("a NODE that doesn't ask: %d", code)
	}
}
