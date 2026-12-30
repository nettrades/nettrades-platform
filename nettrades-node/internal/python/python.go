// =============================================================================
// FILE: nettrades-node/internal/python/python.go
// PURPOSE:
//
//	Runs Python that a model wrote (#648, ADR-050 decision 5): to calculate,
//	to count, to work through a table. Nothing of it runs on the computer
//	itself. Python is a WebAssembly program here (python.zip beside this one,
//	launcher/node-runtime.lock.json), so nobody installs Python, the sandbox is
//	the same on Windows, macOS and Linux, and there is no way to use it
//	without the sandbox.
//
//	The code has:
//	  - its own folder, /work, with copies of the files that it was given; it
//	    is deleted afterwards;
//	  - Python's standard library, to read;
//	  - the time and random numbers.
//	It has no network, no other file, no environment of this computer, and
//	can start no program: WebAssembly has no way to ask for them.
//
//	Every run is a process of its own (Main), with these limits, and an answer
//	says which one ended it: 30 seconds, 512 MB of memory, 64 MB of files,
//	and the text that it may print. On Linux the process has the reduced
//	rights of internal/sandbox as well.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package python

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"

	"github.com/tetratelabs/wazero"
	"github.com/tetratelabs/wazero/api"
	"github.com/tetratelabs/wazero/experimental"
	"github.com/tetratelabs/wazero/experimental/sysfs"
	"github.com/tetratelabs/wazero/imports/wasi_snapshot_preview1"
	"github.com/tetratelabs/wazero/sys"
)

const (
	// Command is the hidden subcommand of nettrades-node that runs one piece
	// of code from its standard input.
	Command = "run-python"

	// File is Python, beside this program in the installation.
	File = "python.zip"
	// Version and Digest are of that file. Another one isn't used.
	Version = "3.15"
	Digest  = "5c16423350e8ea3fc91d197ba17a3bff79e3ff17e4378c8e47f8f69be277ae09"

	Seconds   = 30       // of one run
	MaxCode   = 100_000  // bytes
	MaxFiles  = 50 << 20 // bytes of the files that a run gets
	maxWrites = 64 << 20 // bytes that it may add to them
	maxCount  = 1000     // files in its folder
	maxText   = 12_000   // bytes of what it printed that are kept
	memory    = 512 << 20 / wasmPage
	wasmPage  = 64 << 10

	start = 30 * time.Second // to prepare Python, on a slow computer
	look  = 50 * time.Millisecond
)

// What the process says with its exit code. Those of Python itself are 0 and 1.
const (
	endedWell = 0
	endedCode = 1  // the code failed; Python printed why
	endedTime = 60 // over its time
	endedFile = 61 // python.zip isn't the right one
	notRun    = 62 // it couldn't be started
	notAlone  = 70 // its rights couldn't be reduced (main.go)
)

// begin runs the code as a notebook does: the value of the last line is
// printed too.
//
//go:embed begin.py
var begin string

// Input is a file for the code. Its name can have folders: reports/june.csv.
type Input struct {
	Name    string
	Content []byte
}

// Runner starts the processes, one at a time.
type Runner struct {
	Self    string // this program
	Python  string // python.zip
	Folder  string // where the folders of the runs are made
	Prepare func(cmd *exec.Cmd, work string)
	Seconds int // 0: Seconds

	mu sync.Mutex
}

// ErrMissing: this installation has no Python.
var ErrMissing = errors.New("this NODE came without Python, so it can't run code")

// Ready says why no code can run; nil: it can.
func (r *Runner) Ready() error {
	if info, err := os.Stat(r.Python); err != nil || !info.Mode().IsRegular() {
		return ErrMissing
	}
	return nil
}

// Clear deletes what a run left behind that was cut off with the NODE.
func (r *Runner) Clear() error { return os.RemoveAll(r.Folder) }

// Run gives what the code printed. An error is what ended it, for the model
// and the person, after what was printed until then.
func (r *Runner) Run(ctx context.Context, code string, files []Input) (string, error) {
	if err := r.Ready(); err != nil {
		return "", err
	}
	if len(code) > MaxCode {
		return "", fmt.Errorf("the code is longer than %d characters", MaxCode)
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	if ctx.Err() != nil {
		return "", ctx.Err()
	}
	if err := os.MkdirAll(r.Folder, 0o700); err != nil {
		return "", err
	}
	work, err := os.MkdirTemp(r.Folder, "run-")
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(work)
	inside, err := os.OpenRoot(work)
	if err != nil {
		return "", err
	}
	defer inside.Close()
	given := 0
	for _, f := range files {
		if !fs.ValidPath(f.Name) || !filepath.IsLocal(filepath.FromSlash(f.Name)) || f.Name == "." {
			return "", fmt.Errorf("%q isn't a file name", f.Name)
		}
		if given += len(f.Content); given > MaxFiles {
			return "", fmt.Errorf("the files have more than %d MB together", MaxFiles>>20)
		}
		if err := inside.MkdirAll(path.Dir(f.Name), 0o700); err != nil {
			return "", err
		}
		if err := inside.WriteFile(f.Name, f.Content, 0o600); err != nil {
			return "", err
		}
	}

	seconds := r.Seconds
	if seconds == 0 {
		seconds = Seconds
	}
	// The process ends itself in time. This is for one that doesn't.
	running, stop := context.WithTimeoutCause(ctx, start+time.Duration(seconds)*time.Second, errTime)
	defer stop()
	running, full := context.WithCancelCause(running)
	defer full(nil)
	cmd := exec.CommandContext(running, r.Self, Command, r.Python, work, fmt.Sprint(seconds))
	cmd.Env = []string{} // it needs to know nothing about this computer
	cmd.Stdin = strings.NewReader(code)
	said := &printed{full: func() { full(errText) }}
	cmd.Stdout, cmd.Stderr = said, said
	cmd.WaitDelay = 5 * time.Second
	if r.Prepare != nil {
		r.Prepare(cmd, work)
	}
	if err := cmd.Start(); err != nil {
		return "", fmt.Errorf("Python didn't start: %w", err)
	}
	var watching sync.WaitGroup
	watching.Go(func() { watch(running, work, int64(given)+maxWrites, func() { full(errFull) }) })
	_ = cmd.Wait()
	why := context.Cause(running)
	full(nil)
	watching.Wait()

	text := said.String()
	switch code := cmd.ProcessState.ExitCode(); {
	case ctx.Err() != nil:
		return "", ctx.Err()
	case errors.Is(why, errFull), errors.Is(why, errText):
		return text, why
	case errors.Is(why, errTime), code == endedTime:
		return text, fmt.Errorf("the code was stopped: it ran for more than %d seconds", seconds)
	case code == endedWell:
		if tooMuch(work, int64(given)+maxWrites) { // between two looks
			return text, errFull
		}
		return text, nil
	case code == endedCode:
		return text, errors.New("the code failed")
	case code == endedFile:
		return "", errors.New("the file with Python isn't the one that NETTRADES came with; install NETTRADES again")
	case code == notRun, code == notAlone:
		return "", fmt.Errorf("Python didn't start: %s", text)
	}
	return text, errors.New("the code was stopped: Python ended without saying why")
}

var (
	errTime = errors.New("the time is over")
	errFull = fmt.Errorf("the code was stopped: it wrote more than %d MB or %d files", maxWrites>>20, maxCount)
	errText = errors.New("the code was stopped: it printed too much. Print only what is needed")
)

// watch looks at the folder of a run until it ends.
func watch(ctx context.Context, work string, most int64, full func()) {
	tick := time.NewTicker(look)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			if tooMuch(work, most) {
				full()
				return
			}
		}
	}
}

func tooMuch(work string, most int64) bool {
	size, count := int64(0), 0
	_ = filepath.WalkDir(work, func(name string, e fs.DirEntry, err error) error {
		if err != nil {
			return nil // it was deleted a moment ago
		}
		if count++; count > maxCount+1 {
			return fs.SkipAll
		}
		// Asked of the file itself: on Windows, the list of a folder has the
		// size of an open file only once it is closed.
		if info, err := os.Lstat(name); err == nil && info.Mode().IsRegular() {
			size += info.Size()
		}
		return nil
	})
	return size > most || count > maxCount+1
}

// printed keeps the beginning and the end of what the code prints: the end
// says why it failed.
type printed struct {
	mu   sync.Mutex
	head []byte
	tail []byte
	all  int
	full func()
}

const maxPrinted = 20 << 20 // then the code is stopped

func (p *printed) Write(b []byte) (int, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.all += len(b); p.all > maxPrinted {
		p.full()
	}
	rest := b
	if room := maxText/2 - len(p.head); room > 0 {
		n := min(room, len(rest))
		p.head, rest = append(p.head, rest[:n]...), rest[n:]
	}
	p.tail = append(p.tail, rest...)
	if more := len(p.tail) - maxText/2; more > 0 {
		p.tail = append(p.tail[:0], p.tail[more:]...)
	}
	return len(b), nil
}

func (p *printed) String() string {
	p.mu.Lock()
	defer p.mu.Unlock()
	text := string(p.head) + string(p.tail)
	if left := p.all - len(p.head) - len(p.tail); left > 0 {
		text = fmt.Sprintf("%s\n[%d characters are left out here]\n%s", p.head, left, p.tail)
	}
	return strings.TrimSpace(strings.ToValidUTF8(text, ""))
}

// Main is the process: python.zip, the folder and the seconds are its
// arguments, the code comes from in. The result is the exit code.
func Main(args []string, in io.Reader, out io.Writer) int {
	fail := func(code int, err error) int {
		fmt.Fprintln(out, err)
		return code
	}
	seconds := 0
	if len(args) != 3 {
		return fail(notRun, errors.New("not three arguments"))
	}
	if _, err := fmt.Sscan(args[2], &seconds); err != nil || seconds < 1 {
		return fail(notRun, errors.New("no time"))
	}
	code, err := io.ReadAll(io.LimitReader(in, MaxCode))
	if err != nil {
		return fail(notRun, err)
	}
	file, err := os.ReadFile(args[0])
	if err != nil {
		return fail(notRun, err)
	}
	if sum := sha256.Sum256(file); hex.EncodeToString(sum[:]) != Digest {
		return endedFile
	}
	whole, err := zip.NewReader(bytes.NewReader(file), int64(len(file)))
	if err != nil {
		return fail(notRun, err)
	}
	program, err := fs.ReadFile(whole, "python.wasm")
	if err != nil {
		return fail(notRun, err)
	}

	ctx := experimental.WithCompilationWorkers(context.Background(), max(runtime.NumCPU()/2, 1))
	r := wazero.NewRuntimeWithConfig(ctx, wazero.NewRuntimeConfig().WithMemoryLimitPages(memory).
		WithDebugInfoEnabled(false). // else a failure takes seconds, to describe the inside of Python
		WithCoreFeatures(api.CoreFeaturesV2|experimental.CoreFeaturesExceptionHandling))
	defer r.Close(ctx)
	if _, err := wasi_snapshot_preview1.Instantiate(ctx, r); err != nil {
		return fail(notRun, err)
	}
	ready, err := r.CompileModule(ctx, program)
	if err != nil {
		return fail(notRun, err)
	}
	// The time counts from here: how fast Python is prepared isn't the code's
	// fault. The process has nothing to tidy up, so it ends at once.
	time.AfterFunc(time.Duration(seconds)*time.Second, func() { os.Exit(endedTime) })
	disk := wazero.NewFSConfig().WithFSMount(whole, "/").(sysfs.FSConfig).WithSysFSMount(folderOf(args[1]), "/work")
	_, err = r.InstantiateModule(ctx, ready, wazero.NewModuleConfig().
		WithArgs(Command, "-I", "-S", "-B", "-c", begin, string(code)).
		WithEnv("PYTHONHOME", "/").
		WithStdout(out).WithStderr(out).
		WithFSConfig(disk).
		WithSysWalltime().WithSysNanotime().WithSysNanosleep().WithRandSource(rand.Reader))
	var ended *sys.ExitError
	switch {
	case err == nil:
		return endedWell
	case errors.As(err, &ended) && ended.ExitCode() == 0:
		return endedWell
	case errors.As(err, &ended):
		return endedCode
	}
	return fail(endedCode, err) // such as a memory access that WebAssembly refuses
}
