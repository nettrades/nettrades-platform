//go:build unix

package updater

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// newHost is a Host whose scripts and docker write down how they were called
// and answer from files.
func newHost(t *testing.T) (Host, func() []string) {
	t.Helper()
	dir := t.TempDir()
	root := filepath.Join(dir, "root")
	calls := filepath.Join(dir, "calls")
	script := func(name, body string) {
		write(t, name, "#!/bin/bash\necho \"$(basename \"$0\") $*\" >> "+calls+"\n"+body)
		if err := os.Chmod(name, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	compose := `echo "[INFO] files" >&2
[[ "$NETTRADES_COMPOSE_DIR" == ` + root + `/deploy/docker ]] || exit 9
case "$*" in
  "config --services") printf 'db\napi\n' ;;
  "--profile * config --services") printf 'db\napi\ntrain\nsearch\n' ;;
  *"ps --services"*) printf 'db\napi\ntrain\nleft\n' ;;
  *"config --images"*) printf 'b@sha256:1\na@sha256:2\nb@sha256:1\n' ;;
esac`
	script(filepath.Join(root, "scripts", "compose.sh"), compose)
	script(filepath.Join(root, "scripts", "backup.sh"), "echo '  Backup Location: /b/one.tar.gz'\n")
	script(filepath.Join(root, "scripts", "update-gate.sh"), "echo 'the model does not answer' >&2; exit 1\n")
	script(filepath.Join(dir, "bin", "docker"), `[[ "$1" == info ]] && echo /; exit 0`)
	t.Setenv("PATH", filepath.Join(dir, "bin")+":"+os.Getenv("PATH"))
	return Host{Root: root, Log: &bytes.Buffer{}}, func() []string {
		raw, _ := os.ReadFile(calls)
		return strings.Split(strings.TrimSpace(string(raw)), "\n")
	}
}

func TestTheHostsServicesAndImages(t *testing.T) {
	h, _ := newHost(t)
	// Always "db" and "api"; "train" is optional and runs; "search" is
	// optional and doesn't; "left" is unknown to this version.
	got, err := h.Services(t.Context(), h.Root)
	if err != nil || !slices.Equal(got, []string{"api", "db", "train"}) {
		t.Fatalf("%v %v", got, err)
	}
	images, err := h.Images(t.Context(), h.Root, got)
	if err != nil || !slices.Equal(images, []string{"a@sha256:2", "b@sha256:1"}) {
		t.Fatalf("%v %v", images, err)
	}
}

func TestTheHostStartsWithoutBuildingOrDownloading(t *testing.T) {
	h, calls := newHost(t)
	if err := h.Up(t.Context(), []string{"api", "db"}); err != nil {
		t.Fatal(err)
	}
	want := "compose.sh --profile * up --detach --no-build --pull never --force-recreate --remove-orphans api db"
	if got := calls(); !slices.Equal(got, []string{want}) {
		t.Fatalf("%v", got)
	}
}

func TestTheHostsBackupGateAndSpace(t *testing.T) {
	h, calls := newHost(t)
	if file, err := h.Backup(t.Context()); err != nil || file != "/b/one.tar.gz" {
		t.Fatalf("%q %v", file, err)
	}
	if err := h.Healthy(t.Context()); err == nil || !strings.Contains(err.Error(), "the model does not answer") {
		t.Fatal(err)
	}
	if free, err := h.FreeBytes(t.Context()); err != nil || free <= 0 {
		t.Fatalf("%d %v", free, err)
	}
	if err := h.Pull(t.Context(), "a@sha256:2; touch /tmp/x"); err != nil {
		t.Fatal(err)
	}
	got := calls()
	if got[0] != "backup.sh --auto" || got[len(got)-1] != "docker pull --quiet a@sha256:2; touch /tmp/x" {
		t.Fatalf("%v", got)
	}
}

func TestAStopReachesTheProgram(t *testing.T) {
	h, _ := newHost(t)
	ctx, stop := context.WithTimeout(t.Context(), 200*time.Millisecond)
	defer stop()
	start := time.Now()
	if _, err := h.run(ctx, nil, "sleep", "20"); err == nil {
		t.Fatal("no error")
	}
	if took := time.Since(start); took > 5*time.Second {
		t.Fatalf("took %s", took)
	}
}
