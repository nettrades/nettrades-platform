package updater

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// Platform is what the updater asks of the installation and of Docker. tree
// is the folder of the version whose Compose files count.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
type Platform interface {
	// Healthy runs the health gate of the installed version once.
	Healthy(ctx context.Context) error
	// Backup makes a complete backup and returns its file.
	Backup(ctx context.Context) (string, error)
	// Services returns the services that belong to tree's version: those that
	// always run, and of the optional ones those that run now.
	Services(ctx context.Context, tree string) ([]string, error)
	// Images returns the images of these services.
	Images(ctx context.Context, tree string, services []string) ([]string, error)
	// Pull downloads one image.
	Pull(ctx context.Context, image string) error
	// Up starts these services of the installed version, and stops those that
	// it doesn't have. It downloads and builds nothing.
	Up(ctx context.Context, services []string) error
	// RemoveImage deletes an image that nothing uses.
	RemoveImage(ctx context.Context, image string) error
	// FreeBytes is the space left where images and backups go.
	FreeBytes(ctx context.Context) (int64, error)
	// Console gives the administration a report and returns its answer, both
	// as JSON.
	Console(ctx context.Context, report []byte) ([]byte, error)
}

// Host is the Platform of a real installation in the folder Root. It calls
// programs with lists of arguments, never through a shell's text.
type Host struct {
	Root string
	Log  io.Writer
}

func (h Host) deploy() string { return filepath.Join(h.Root, "deploy", "docker") }

// run returns what the program wrote to its standard output. Everything it
// wrote to standard error goes to the log; an error has its last lines.
func (h Host) run(ctx context.Context, env []string, name string, args ...string) (string, error) {
	return h.feed(ctx, nil, env, name, args...)
}

// feed is run with something on the program's standard input.
func (h Host) feed(ctx context.Context, in io.Reader, env []string, name string, args ...string) (string, error) {
	cmd := exec.CommandContext(ctx, name, args...)
	cmd.Stdin = in
	cmd.Dir = h.Root
	cmd.Env = append(os.Environ(), env...)
	// Asked to stop first, so that a script can clean up after itself.
	cmd.Cancel = func() error { return cmd.Process.Signal(os.Interrupt) }
	cmd.WaitDelay = 30 * time.Second
	var out bytes.Buffer
	last := &tail{keep: 2000}
	cmd.Stdout = io.MultiWriter(&out, last)
	cmd.Stderr = io.MultiWriter(h.Log, last)
	if err := cmd.Run(); err != nil {
		if ctx.Err() != nil {
			err = context.Cause(ctx)
		}
		return "", fmt.Errorf("%s: %w: %s", filepath.Base(name), err, last)
	}
	return out.String(), nil
}

// compose calls Docker Compose with tree's files for this installation:
// scripts/compose.sh knows which files count here, for example the one for a
// graphics card.
func (h Host) compose(ctx context.Context, tree string, args ...string) (string, error) {
	return h.run(ctx, []string{"NETTRADES_COMPOSE_DIR=" + h.deploy()}, "bash",
		append([]string{filepath.Join(tree, "scripts", "compose.sh")}, args...)...)
}

// Healthy runs scripts/update-gate.sh.
func (h Host) Healthy(ctx context.Context) error {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Minute)
	defer cancel()
	out, err := h.run(ctx, nil, "bash", filepath.Join(h.Root, "scripts", "update-gate.sh"))
	_, _ = io.WriteString(h.Log, out)
	return err
}

// Backup runs scripts/backup.sh. The backup stays on this computer.
func (h Host) Backup(ctx context.Context) (string, error) {
	ctx, cancel := context.WithTimeout(ctx, 6*time.Hour)
	defer cancel()
	out, err := h.run(ctx, nil, "bash", filepath.Join(h.Root, "scripts", "backup.sh"), "--auto")
	if err != nil {
		return "", err
	}
	_, _ = io.WriteString(h.Log, out)
	for _, line := range strings.Split(out, "\n") {
		if _, file, ok := strings.Cut(line, "Backup Location: "); ok {
			return strings.TrimSpace(file), nil
		}
	}
	return "", fmt.Errorf("backup.sh didn't say where the backup is")
}

// Services asks Compose.
func (h Host) Services(ctx context.Context, tree string) ([]string, error) {
	always, err := h.compose(ctx, tree, "config", "--services")
	if err != nil {
		return nil, err
	}
	all, err := h.compose(ctx, tree, "--profile", "*", "config", "--services")
	if err != nil {
		return nil, err
	}
	running, err := h.compose(ctx, h.Root, "--profile", "*", "ps", "--services", "--status", "running")
	if err != nil {
		return nil, err
	}
	gone := minus(strings.Fields(running), strings.Fields(all))
	return union(strings.Fields(always), minus(strings.Fields(running), gone)), nil
}

// Images asks Compose.
func (h Host) Images(ctx context.Context, tree string, services []string) ([]string, error) {
	out, err := h.compose(ctx, tree, append([]string{"--profile", "*", "config", "--images"}, services...)...)
	if err != nil {
		return nil, err
	}
	return union(strings.Fields(out), nil), nil
}

// Pull downloads an image, three times at most.
func (h Host) Pull(ctx context.Context, image string) error {
	var err error
	for try := range 3 {
		if try > 0 {
			select {
			case <-ctx.Done():
				return context.Cause(ctx)
			case <-time.After(time.Duration(try) * 15 * time.Second):
			}
		}
		if _, err = h.run(ctx, nil, "docker", "pull", "--quiet", image); err == nil {
			return nil
		}
	}
	return err
}

// Up makes every container again: a changed settings file only reaches a
// container that starts.
func (h Host) Up(ctx context.Context, services []string) error {
	ctx, cancel := context.WithTimeout(ctx, 30*time.Minute)
	defer cancel()
	_, err := h.compose(ctx, h.Root, append([]string{"--profile", "*", "up", "--detach",
		"--no-build", "--pull", "never", "--force-recreate", "--remove-orphans"}, services...)...)
	return err
}

// RemoveImage never forces: an image in use stays.
func (h Host) RemoveImage(ctx context.Context, image string) error {
	_, err := h.run(ctx, nil, "docker", "image", "rm", image)
	return err
}

// FreeBytes looks at the disk with Docker's data.
func (h Host) FreeBytes(ctx context.Context) (int64, error) {
	dir, err := h.run(ctx, nil, "docker", "info", "--format", "{{.DockerRootDir}}")
	if err == nil {
		if free, err := freeBytes(strings.TrimSpace(dir)); err == nil {
			return free, nil
		}
	}
	return freeBytes(h.Root) // Docker's folder may be closed to this account
}

// Console runs src/core/update_console.py where the Coordinator runs. So the
// Coordinator needs no way to this computer, and no door is open for this.
func (h Host) Console(ctx context.Context, report []byte) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, time.Minute)
	defer cancel()
	h.Log = io.Discard // the error has the last lines
	out, err := h.feed(ctx, bytes.NewReader(report), []string{"NETTRADES_COMPOSE_DIR=" + h.deploy()}, "bash",
		filepath.Join(h.Root, "scripts", "compose.sh"), "exec", "-T", "langgraph-server", "python", "update_console.py")
	return []byte(out), err
}

// tail remembers the end of what was written to it. A program's two outputs
// arrive at the same time.
type tail struct {
	mu   sync.Mutex
	keep int
	last []byte
}

func (t *tail) Write(p []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	t.last = append(t.last, p...)
	if len(t.last) > t.keep {
		t.last = t.last[len(t.last)-t.keep:]
	}
	return len(p), nil
}

func (t *tail) String() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	return strings.TrimSpace(string(t.last))
}
