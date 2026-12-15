package main

// =============================================================================
// FILE: nettrades-netsvc/daemon.go
// PURPOSE:
//   Platform-neutral daemon core: parse flags, create the API token, wire the
//   engine / downloader / GPU providers into the loopback HTTP API, and run
//   until the context is cancelled or POST /v1/shutdown arrives.
//   On startup it prints ONE line of JSON to stdout,
//     {"event":"listening","addr":"127.0.0.1:47800","token_backend":"..."}
//   so the Launcher knows the API is up. The token itself is never printed.
// =============================================================================

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/secrets"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/supervisor"
)

// DefaultAddr is the daemon's default API address. Loopback only.
const DefaultAddr = "127.0.0.1:47800"

type options struct {
	Addr      string
	DataDir   string
	ServerBin string
	TokenFile string // service mode: token lives in this file, not a keychain
	LogFile   string
	LlamaArgs []string
	Service   bool

	// Logf is set by the caller; nil means log.Printf.
	Logf func(string, ...any)
	// Stdout receives the "listening" line. nil means os.Stdout.
	Stdout io.Writer
	// Providers overrides GPU detection (tests).
	Providers []gpu.Provider
	// ExtraEnv is added to llama-server's environment (tests).
	ExtraEnv []string
}

type multiFlag []string

func (m *multiFlag) String() string     { return strings.Join(*m, " ") }
func (m *multiFlag) Set(v string) error { *m = append(*m, v); return nil }

// defaultDataDir is the per-user data directory (models, logs).
func defaultDataDir() string {
	if runtime.GOOS == "windows" {
		if b := os.Getenv("LOCALAPPDATA"); b != "" {
			return filepath.Join(b, "NETTRADES", "node")
		}
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return filepath.Join(os.TempDir(), "nettrades-node")
	}
	if runtime.GOOS == "darwin" {
		return filepath.Join(home, "Library", "Application Support", "NETTRADES", "node")
	}
	if x := os.Getenv("XDG_DATA_HOME"); x != "" {
		return filepath.Join(x, "nettrades-node")
	}
	return filepath.Join(home, ".local", "share", "nettrades-node")
}

// defaultServerBin looks for llama-server next to this executable (the
// installer ships it there), then on PATH.
func defaultServerBin() string {
	name := "llama-server"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	if exe, err := os.Executable(); err == nil {
		p := filepath.Join(filepath.Dir(exe), name)
		if fi, err := os.Stat(p); err == nil && fi.Mode().IsRegular() {
			return p
		}
	}
	if p, err := exec.LookPath(name); err == nil {
		return p
	}
	return name
}

func parseRunArgs(args []string) (options, error) {
	var o options
	var llama multiFlag
	fs := flag.NewFlagSet("run", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	fs.StringVar(&o.Addr, "addr", DefaultAddr, "loopback address for the API")
	fs.StringVar(&o.DataDir, "data-dir", "", "data directory (models/ and logs live here)")
	fs.StringVar(&o.ServerBin, "server-bin", "", "path to llama-server")
	fs.StringVar(&o.TokenFile, "token-file", "", "keep the API token in this file instead of the OS keychain (service mode)")
	fs.StringVar(&o.LogFile, "log-file", "", "log file (default: stderr)")
	fs.BoolVar(&o.Service, "service", false, "running under the Windows SCM")
	fs.Var(&llama, "llama-arg", "extra llama-server argument; repeat for several")
	if err := fs.Parse(args); err != nil {
		return o, err
	}
	if fs.NArg() != 0 {
		return o, fmt.Errorf("unexpected arguments: %v", fs.Args())
	}
	if o.DataDir == "" {
		o.DataDir = defaultDataDir()
	}
	if o.ServerBin == "" {
		o.ServerBin = defaultServerBin()
	}
	o.LlamaArgs = []string(llama)
	if len(o.LlamaArgs) == 0 {
		o.LlamaArgs = []string{"-ngl", "99"}
	}
	return o, nil
}

func runCmd(args []string) int {
	o, err := parseRunArgs(args)
	if err != nil {
		fmt.Fprintln(os.Stderr, "run:", err)
		return 2
	}
	if o.LogFile != "" {
		f, err := os.OpenFile(o.LogFile, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
		if err != nil {
			fmt.Fprintln(os.Stderr, "run: log file:", err)
			return 1
		}
		defer f.Close()
		log.SetOutput(f)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := runDaemon(ctx, o); err != nil {
		fmt.Fprintln(os.Stderr, "nettrades-node:", err)
		return 1
	}
	return 0
}

// tokenStores picks where the API token lives.
func tokenStores(o options) ([]secrets.Store, error) {
	if o.TokenFile != "" {
		return []secrets.Store{secrets.FileStore{Path: o.TokenFile}}, nil
	}
	return secrets.Default()
}

// runDaemon runs until ctx is cancelled or POST /v1/shutdown. It always stops
// llama-server before returning.
func runDaemon(ctx context.Context, o options) error {
	logf := o.Logf
	if logf == nil {
		logf = log.Printf
	}
	out := o.Stdout
	if out == nil {
		out = os.Stdout
	}
	stores, err := tokenStores(o)
	if err != nil {
		return err
	}
	token, backend, err := secrets.LoadOrCreate(stores...)
	if err != nil {
		return err
	}
	if backend == "file" && o.TokenFile == "" {
		logf("WARNING: no OS keychain available; API token is stored in a 0600 file")
	}

	modelsDir := filepath.Join(o.DataDir, "models")
	if err := os.MkdirAll(modelsDir, 0o755); err != nil {
		return err
	}
	scfg := supervisor.Config{StopTimeout: 10 * time.Second}
	if len(o.ExtraEnv) > 0 {
		scfg.Env = append(os.Environ(), o.ExtraEnv...)
	}
	eng := engine.New(engine.Config{
		ServerBin: o.ServerBin, ModelsDir: modelsDir, ExtraArgs: o.LlamaArgs,
		Logf: logf, Super: scfg,
	})
	dl := models.NewDownloader(modelsDir)

	providers := o.Providers
	if providers == nil {
		providers = gpu.DefaultProviders()
	}

	runCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	handler := api.New(api.Deps{
		Token: token, Version: Version, Engine: eng, Downloads: dl, BaseCtx: runCtx,
		GPUs:     func(c context.Context) gpu.Result { return gpu.Detect(c, providers) },
		Shutdown: cancel,
	})
	ln, err := api.Listen(o.Addr)
	if err != nil {
		return err
	}
	srv := &http.Server{Handler: handler, ReadHeaderTimeout: 10 * time.Second}
	srvErr := make(chan error, 1)
	go func() { srvErr <- srv.Serve(ln) }()

	line, _ := json.Marshal(map[string]string{
		"event": "listening", "addr": ln.Addr().String(), "token_backend": backend,
	})
	fmt.Fprintln(out, string(line))
	logf("nettrades-node %s listening on %s (token in %s)", Version, ln.Addr(), backend)

	var result error
	select {
	case <-runCtx.Done():
	case err := <-srvErr:
		if !errors.Is(err, http.ErrServerClosed) {
			result = err
		}
	}

	// Orderly stop: no new requests, then llama-server, then wait for any
	// download goroutines to notice the cancelled context.
	shutCtx, done := context.WithTimeout(context.Background(), 20*time.Second)
	defer done()
	cancel()
	_ = srv.Shutdown(shutCtx)
	if err := eng.Close(shutCtx); err != nil && result == nil {
		result = err
	}
	dl.Wait()
	logf("nettrades-node stopped")
	return result
}
