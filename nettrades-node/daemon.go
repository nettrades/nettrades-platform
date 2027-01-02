package main

// =============================================================================
// FILE: nettrades-node/daemon.go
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
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/admission"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/agent"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/answering"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/awake"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/documents"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/embedder"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gguf"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/giveback"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/logfile"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/modelset"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/pdf"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/presence"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/preset"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/sandbox"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/secrets"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/selling"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/standby"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/supervisor"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/worker"
)

// DefaultAddr is the daemon's default API address. Loopback only.
const DefaultAddr = "127.0.0.1:47800"

type options struct {
	Addr      string
	DataDir   string
	ServerBin string
	Python    string // python.zip; empty: beside this program
	TokenFile string // service mode: token lives in this file, not a keychain
	LogFile   string
	LlamaArgs []string // nil = choose from detected GPUs (llamaArgsFor)
	Service   bool
	// presence says whether somebody is at the computer; nil asks the system.
	// Tests have their own.
	presence func(context.Context) (presence.State, error)
	// ExitWithParent: stop when stdin closes (the spawning Launcher has gone).
	ExitWithParent bool
	// ReadyWithin bounds a model load (default 120s). Tests shorten it.
	ReadyWithin time.Duration

	// Logf is set by the caller; nil means log.Printf.
	Logf func(string, ...any)
	// Stdout receives the "listening" line. nil means os.Stdout.
	Stdout io.Writer
	// Providers overrides GPU detection (tests).
	Providers []gpu.Provider
	// ExtraEnv is added to llama-server's environment (tests).
	ExtraEnv []string

	// The GPU worker role (#181): Role "worker" also runs rpc-server, one
	// per GPU, on RPCHost (one specific address, never every interface).
	Role       string // "node" (default) or "worker"
	RPCHost    string
	RPCPort    int
	RPCBin     string
	RPCAccount string
	RPCCache   bool   // keep the parts of models on the disk (#943)
	RPCAllow   string // the Coordinator's address, the only one rpc-server admits (#196)
	// DrainSeconds is how long a stopping worker keeps rpc-server running,
	// after telling its Coordinator, for work already on it to finish
	// (drain.go). 0 switches the wait off.
	DrainSeconds int
	// EngineSandbox is "auto" (the default: confine llama-server with
	// Landlock where the kernel has it, internal/sandbox) or "off".
	EngineSandbox string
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
func defaultServerBin() string { return findNextToExe("llama-server") }

// findNextToExe finds a llama.cpp program: next to the daemon first (the
// bundled build), then on PATH; otherwise the bare name, so the error names it.
func findNextToExe(name string) string {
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
	o, _, err := parseRunFlags(args)
	return o, err
}

// parseRunFlags parses the run flags and also reports which flags were given
// on the command line, so `install` can tell an explicit --rpc-bin from the
// default (installRunArgs).
func parseRunFlags(args []string) (options, map[string]bool, error) {
	var o options
	var llama multiFlag
	fs := flag.NewFlagSet("run", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	fs.StringVar(&o.Addr, "addr", DefaultAddr, "loopback address for the API")
	fs.StringVar(&o.DataDir, "data-dir", "", "data directory (models/ and logs live here)")
	fs.StringVar(&o.ServerBin, "server-bin", "", "path to llama-server")
	fs.StringVar(&o.Python, "python-zip", "", "path to python.zip, for the code that a model writes (default: beside this program)")
	fs.StringVar(&o.TokenFile, "token-file", "", "keep the API token in this file instead of the OS keychain (service mode)")
	fs.StringVar(&o.LogFile, "log-file", "", "log file (default: stderr)")
	fs.BoolVar(&o.Service, "service", false, "running under the Windows SCM")
	fs.BoolVar(&o.ExitWithParent, "exit-with-parent", false, "stop when stdin closes, i.e. when the process that spawned the daemon has gone (used by the Launcher)")
	fs.Var(&llama, "llama-arg", "extra llama-server argument; repeat for several")
	fs.StringVar(&o.Role, "role", "node", "node, or worker: also run rpc-server, one per GPU, for a Coordinator (#181)")
	fs.StringVar(&o.RPCHost, "rpc-host", "", "worker: the one address rpc-server listens on (the WireGuard or LAN address)")
	fs.IntVar(&o.RPCPort, "rpc-port", worker.DefaultBasePort, "worker: the first rpc-server port")
	fs.StringVar(&o.RPCBin, "rpc-bin", "", "worker: path to rpc-server")
	fs.StringVar(&o.RPCAllow, "rpc-allow", "", "worker: the Coordinator's IP address, the only one rpc-server admits (default: from the enrolment)")
	fs.StringVar(&o.RPCAccount, "rpc-account", worker.DefaultAccount, "worker: the account rpc-server runs under when the daemon runs as root (Linux)")
	fs.BoolVar(&o.RPCCache, "rpc-cache", true, "worker: keep the parts of models that this computer gets in the folder LLAMA_CACHE, so that the next start of the cluster needn't send them again; false: don't")
	fs.IntVar(&o.DrainSeconds, "drain-seconds", DefaultDrainSeconds, fmt.Sprintf("worker: when stopping, how long rpc-server keeps running for work already on it, after the Coordinator is told (0 to %d)", MaxDrainSeconds))
	fs.StringVar(&o.EngineSandbox, "engine-sandbox", "auto", "auto: run llama-server with reduced rights where the kernel allows it (Linux Landlock); off: without them")
	if err := fs.Parse(args); err != nil {
		return o, nil, err
	}
	if o.EngineSandbox != "auto" && o.EngineSandbox != "off" {
		return o, nil, fmt.Errorf("--engine-sandbox must be auto or off, not %q", o.EngineSandbox)
	}
	given := map[string]bool{}
	fs.Visit(func(f *flag.Flag) { given[f.Name] = true })
	switch o.Role {
	case "node":
	case "worker":
		if o.DrainSeconds < 0 || o.DrainSeconds > MaxDrainSeconds {
			return o, nil, fmt.Errorf("--drain-seconds must be 0 to %d, not %d", MaxDrainSeconds, o.DrainSeconds)
		}
		if o.RPCHost == "" {
			return o, nil, fmt.Errorf("--role worker needs --rpc-host: the one address rpc-server listens on")
		}
		if o.RPCBin == "" {
			o.RPCBin = findNextToExe("rpc-server")
		}
	default:
		return o, nil, fmt.Errorf("--role must be node or worker, not %q", o.Role)
	}
	if fs.NArg() != 0 {
		return o, nil, fmt.Errorf("unexpected arguments: %v", fs.Args())
	}
	if o.DataDir == "" {
		o.DataDir = defaultDataDir()
	}
	// The engine and other programs are started in folders of their own.
	folder, err := filepath.Abs(o.DataDir)
	if err != nil {
		return o, nil, fmt.Errorf("--data-dir: %w", err)
	}
	o.DataDir = folder
	if o.ServerBin == "" {
		o.ServerBin = defaultServerBin()
	}
	o.LlamaArgs = []string(llama) // empty: decided from the GPUs at startup
	return o, given, nil
}

func runCmd(args []string) int {
	o, err := parseRunArgs(args)
	if err != nil {
		fmt.Fprintln(os.Stderr, "run:", err)
		return 2
	}
	if o.LogFile != "" {
		w, err := logfile.Open(o.LogFile, 0, 0)
		if err != nil {
			fmt.Fprintln(os.Stderr, "run: log file:", err)
			return 1
		}
		defer w.Close()
		log.SetOutput(w)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if o.ExitWithParent {
		survivePipeClose()
		var cancel context.CancelFunc
		ctx, cancel = exitWithParent(ctx, os.Stdin, log.Printf)
		defer cancel()
	}
	if err := runDaemon(ctx, o); err != nil {
		fmt.Fprintln(os.Stderr, "nettrades-node:", err)
		return 1
	}
	return 0
}

// tokenStores picks where the API token lives.
func tokenStores(o options) ([]secrets.Store, error) {
	if o.TokenFile != "" {
		if err := checkTokenFile(o.TokenFile); err != nil {
			return nil, err
		}
		return []secrets.Store{secrets.FileStore{Path: o.TokenFile}}, nil
	}
	return secrets.Default()
}

// llamaArgsFor picks the llama-server arguments. Without --llama-arg they
// are the host safety defaults (internal/hostsafety, issue #171): layers
// placed by --fit with a GPU memory reserve, smaller GPU batches when a
// display is driven, low priority, no busy-waiting, and cores left for the
// person using the computer. --llama-arg replaces all of them, for operators
// who tune the engine by hand; the second result is then true so the caller
// can warn that the safety defaults are off.
func llamaArgsFor(explicit []string, h hostsafety.Host) ([]string, bool) {
	if len(explicit) > 0 {
		return explicit, true
	}
	return hostsafety.LlamaArgs(h), false
}

// Shutdown budget. Must stay well under the service managers' stop timeouts
// (systemd TimeoutStopSec=90, launchd ExitTimeOut 90, Windows preshutdown
// 30s). A GPU worker drains first (drain.go); MaxDrainSeconds allows for it.
const (
	engineStopBudget   = 15 * time.Second
	httpDrainBudget    = 5 * time.Second
	downloadStopBudget = 5 * time.Second
)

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
	tok, err := secrets.LoadOrCreate(stores...)
	if err != nil {
		return err
	}
	if tok.Replaced != "" {
		logf("WARNING: the stored API token in %s was corrupt and has been replaced", tok.Replaced)
	}
	if tok.Backend == "file" && o.TokenFile == "" {
		logf("WARNING: no OS keychain available; API token is stored in a 0600 file")
	}

	modelsDir := filepath.Join(o.DataDir, "models")
	if err := os.MkdirAll(modelsDir, 0o755); err != nil {
		return err
	}

	providers := o.Providers
	if providers == nil {
		providers = gpu.DefaultProviders()
	}
	gpus := &gpu.Cache{Providers: providers, TTL: 3 * time.Second, Timeout: 8 * time.Second}
	llamaArgs, manual := llamaArgsFor(o.LlamaArgs, hostsafety.Detect(gpus.Get(ctx)))
	if manual {
		logf("WARNING: --llama-arg replaces the host safety defaults (GPU memory reserve, low priority, thread limit); the engine may slow or freeze this computer's desktop")
	}
	logf("llama-server arguments: %v", llamaArgs)

	// Each llama-server process (including restarts) gets the system memory
	// limits: Linux marks it to be stopped first when memory runs out; Windows
	// caps its memory with a Job Object (internal/hostsafety).
	totalRAM := hostsafety.TotalRAM()
	scfg := supervisor.Config{StopTimeout: 10 * time.Second, OnStart: func(pid int) error {
		return hostsafety.ApplyToEngine(pid, totalRAM)
	}}
	if len(o.ExtraEnv) > 0 {
		scfg.Env = append(os.Environ(), o.ExtraEnv...)
	}
	// The second engine, for the search by meaning (#647, internal/embedder),
	// may read its own model only.
	meaningDir := filepath.Join(o.DataDir, "document-search")
	meaningCfg := scfg
	// The memory check before a model loads (#102, memory_check.go). The
	// setting in force comes from the policy, which is opened below: until
	// then (and if it can't be read) the default, Balanced, applies.
	var polForCheck atomic.Pointer[policy.Store]
	// Which models may run (#616). A NODE of an organisation whose rule can't
	// be read runs none.
	var enrolled atomic.Bool
	own := &ownModels{rule: func() policy.OwnModels {
		p := polForCheck.Load()
		switch {
		case p != nil && p.Enrolled() == enrolled.Load():
			return p.Effective(time.Now()).OwnModels
		case enrolled.Load():
			return policy.KnownOwnModels(nil)
		}
		return policy.AnyModel()
	}}
	// Its database is opened below, before the first question. Without one
	// nothing is chosen.
	chosen := &modelset.Store{}
	offload, reserve := engineMemoryArgs(llamaArgs)
	var cardUnused atomic.Pointer[string] // why the graphics card isn't used (card_used.go)
	memCheck := &memoryCheck{
		gpus: gpus.Get,
		setting: func() string {
			if p := polForCheck.Load(); p != nil {
				return p.Effective(time.Now()).MemoryCheck
			}
			return admission.Balanced
		},
		offload:   offload,
		reserve:   reserve,
		available: hostsafety.AvailableRAM,
		capBytes:  hostsafety.MemoryCapBytes(totalRAM),
		info:      gguf.ReadFile,
		chosen:    chosen.Get,
		logf:      logf,
	}
	// The engine runs with reduced rights (#190): this program starts
	// itself again as `sandbox-exec`, which confines itself with Landlock
	// and then becomes llama-server (internal/sandbox). Off only when asked.
	serverBin := o.ServerBin
	sandboxLevel := sandbox.Detect(o.EngineSandbox != "off")
	self, err := os.Executable()
	if err != nil {
		return fmt.Errorf("can't find this program: %w", err)
	}
	pdfs := &pdf.Reader{Self: self} // starts this program again too (#647)
	// So does the code that a model writes (#648). Python is beside this program.
	code := &python.Runner{Self: self, Python: filepath.Join(filepath.Dir(self), python.File), Folder: filepath.Join(o.DataDir, "code")}
	if o.Python != "" {
		code.Python = o.Python
	}
	if err := code.Clear(); err != nil {
		logf("code: what an earlier run left can't be deleted: %v", err)
	}
	if sandboxLevel == sandbox.LevelFull || sandboxLevel == sandbox.LevelPartial {
		// It gets its file from the NODE, and needs nothing else.
		pdfs.Prepare = func(cmd *exec.Cmd) { sandbox.Wrap(cmd, self, sandbox.AlonePolicy()) }
		code.Prepare = func(cmd *exec.Cmd, work string) {
			p := sandbox.AlonePolicy()
			p.Read, p.Write = append(p.Read, code.Python), append(p.Write, work)
			sandbox.Wrap(cmd, self, p)
		}
		if p, err := exec.LookPath(serverBin); err == nil {
			serverBin = p
		}
		if serverBin, err = filepath.Abs(serverBin); err != nil {
			return fmt.Errorf("engine sandbox: %w", err)
		}
		absModels, err := filepath.Abs(modelsDir)
		if err != nil {
			return fmt.Errorf("engine sandbox: %w", err)
		}
		absRun, err := filepath.Abs(filepath.Join(o.DataDir, "run"))
		if err != nil {
			return fmt.Errorf("engine sandbox: %w", err)
		}
		pol := sandbox.EnginePolicy(serverBin, absModels, absRun)
		scfg.Prepare = func(cmd *exec.Cmd) { sandbox.Wrap(cmd, self, pol) }
		absMeaning, err := filepath.Abs(meaningDir)
		if err != nil {
			return fmt.Errorf("engine sandbox: %w", err)
		}
		forMeaning := sandbox.EnginePolicy(serverBin, absMeaning, absRun)
		meaningCfg.Prepare = func(cmd *exec.Cmd) { sandbox.Wrap(cmd, self, forMeaning) }
	}
	logf("engine sandbox: %s", sandboxLevel)
	eng := engine.New(engine.Config{
		ServerBin: serverBin, ModelsDir: modelsDir, ExtraArgs: llamaArgs,
		ReadyWithin: o.ReadyWithin, Logf: logf, Super: scfg,
		RunDir: filepath.Join(o.DataDir, "run"),
		Admit:  memCheck.admit,
		// What the person chose for each model (#296).
		Chosen: func(ctx context.Context, model string) ([]string, error) {
			set, err := chosen.Get(ctx, model)
			return set.Args(), err
		},
		// Which models the organisation allows (#616).
		Allowed: own.allowed,
	})
	dl := models.NewDownloader(modelsDir)
	meaningDL := models.NewDownloader(meaningDir)
	meaning := embedder.New(engine.Config{
		ServerBin: serverBin, ModelsDir: meaningDir, ReadyWithin: o.ReadyWithin, Logf: logf, Super: meaningCfg, RunDir: filepath.Join(o.DataDir, "run"),
	}, meaningDL, hostsafety.AvailableRAM)

	// The NODE's database (#9). Without it the models still answer, but
	// nothing is saved, and application keys (#178) are switched off, never
	// empty: an empty store would silently revoke every key. The Launcher's
	// token still works.
	var keys api.Keys
	var conversations api.Conversations
	var presets api.Presets
	var chats *history.Store
	var tools *agent.Runner
	// What counts for the saved conversations (#644). Both are set below,
	// before anything asks.
	var pol *policy.Store
	var organisation string
	saved, err := store.Open(ctx, filepath.Join(o.DataDir, "node.db"))
	if err != nil {
		logf("WARNING: conversations aren't saved and application keys are switched off: %v", err)
	} else {
		defer saved.Close()
		chosen.DB = saved
		if ks, err := appkeys.Open(ctx, saved, filepath.Join(o.DataDir, "keys.json")); err != nil {
			logf("WARNING: application keys are switched off: %v", err)
		} else {
			keys = ks
		}
		places := secrets.DataStores(o.DataDir, o.TokenFile != "")
		chats = history.New(saved, func(fits func(string) bool, create bool) (string, error) {
			return secrets.DataKey(places, fits, create)
		}, func() history.Rules {
			if pol == nil {
				return history.Rules{Organisation: organisation, Rule: policy.KnownChats(nil)}
			}
			e := pol.Effective(time.Now())
			r := history.Rules{Organisation: organisation, DeleteDays: e.Chats.DeleteDays, Everywhere: !e.Chats.SetByOrganisation}
			if e.Organisation != nil {
				r.Rule = e.Organisation.Chats
			}
			return r
		})
		conversations = chats
		presets = preset.New(saved, chats)
		// The assistant's tools (#645). They are off until the person has
		// chosen a folder.
		tools = &agent.Runner{Record: agent.NewRecord(saved, o.DataDir), Allowed: func() error {
			switch {
			case o.Service || isRoot():
				return errors.New("this NODE runs for the whole computer and not for one person, so the assistant can't look into a person's folders or documents, or run code")
			case pol == nil:
				return errors.New("the settings can't be read, so the assistant's tools can't be used")
			case !pol.Effective(time.Now()).AgentTools:
				return errors.New("your organisation hasn't allowed the assistant to look into folders or documents, or run code, on this computer")
			}
			return nil
		}, Changes: func() error {
			if pol == nil || !pol.Effective(time.Now()).AgentChanges {
				return errors.New("your organisation hasn't allowed the assistant to change files on this computer")
			}
			return nil
		}, Documents: documents.New(saved, chats)}
	}

	runCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	if tools != nil {
		tools.Documents.Meaning = meaning
		tools.Documents.PDF = pdfs.Read
		tools.Python = code
		// The questions to the person end when the daemon stops.
		tools.Desk = agent.NewDesk(runCtx)
		// The programs with tools that the person added (#646). They run as
		// this person, so there are none on a NODE for the whole computer.
		servers := &agent.Servers{DB: saved, Vault: chats, Version: Version, Dir: startIn(o.DataDir), Allowed: func(command string, args []string) error {
			switch {
			case o.Service || isRoot():
				return errors.New("this NODE runs for the whole computer and not for one person, so it starts no other programs")
			case pol == nil:
				return errors.New("the settings can't be read, so no other program is started")
			case !pol.Effective(time.Now()).ServerAllowed(command, args):
				return errors.New("your organisation hasn't allowed this program")
			}
			return nil
		}}
		tools.Servers = servers
		stopped := make(chan struct{})
		go func() { servers.Tidy(runCtx); close(stopped) }()
		defer func() { cancel(); <-stopped }()
	}
	// Work started in the background (the Coordinator link, the engine
	// check) ends before runDaemon returns: it is cancelled, then waited
	// for, so nothing runs or logs after the daemon has stopped (#228).
	var background sync.WaitGroup
	defer func() {
		cancel()
		background.Wait()
	}()
	// The Coordinator link (#181): signed heartbeats when this NODE is
	// enrolled. A NODE that isn't enrolled works on its own, as before.
	// The GPU worker role (#181): rpc-server, one per GPU. Nothing is
	// started if the address is wrong or, as root, the account is missing.
	var workers *worker.Workers
	var fwGuard *firewallGuard
	// Whether this computer has a monitor: the cards of a GPU worker that drive
	// one keep more of their memory back (internal/worker).
	monitor := hostsafety.NewMonitor(func() []gpu.Info { return gpus.Get(runCtx).GPUs })
	if o.Role == "worker" {
		// rpc-server and its firewall check have their own context, which
		// ends after the drain (drain.go), not when the stop is asked for:
		// work already on rpc-server can then finish, and the firewall is
		// still checked while it does. It ends on every return (defer).
		workerCtx, workerCancel := context.WithCancel(context.WithoutCancel(runCtx))
		defer workerCancel()
		w, err := startWorkers(workerCtx, o, gpus.Get(runCtx), logf)
		if err != nil {
			return fmt.Errorf("GPU worker: %w", err)
		}
		workers = w
		// Deferred after workerCancel, so it runs first: rpc-server is
		// stopped, within its time limit, before the firewall check ends.
		defer workers.Stop()
		// While rpc-server runs, its firewall rule is checked again every
		// 30 seconds; rpc-server stops if it can't be confirmed (#233).
		if fwGuard, err = newWorkerFirewallGuard(o, workers, logf); err != nil {
			return fmt.Errorf("GPU worker: %w", err)
		}
		background.Go(func() { fwGuard.Run(workerCtx) })
		if workers.Cache != nil {
			background.Go(func() { workers.Cache.Run(workerCtx) })
		}
	}

	link, err := coordinatorLink(o.DataDir, gpus.Get, logf)
	// Closed when the heartbeat loop has returned (drain.go waits for it).
	linkDone := make(chan struct{})
	linkErr := ""
	if err != nil {
		linkErr = err.Error()
		logf("WARNING: not connected to a Coordinator: %v", err)
	}
	if link != nil && workers != nil {
		// A worker reports its rpc-server addresses, and offers each GPU's
		// memory less the host safety reserve (internal/worker).
		link.Body = func(ctx context.Context) coordlink.Beat {
			g := gpus.Get(ctx)
			b := coordlink.BeatFromGPUs(g)
			b.PerGPUVRAMMB = worker.ReportedVRAM(workers.Procs, monitor.Seen())
			b.VRAMTotalMB = 0
			for _, v := range b.PerGPUVRAMMB {
				b.VRAMTotalMB += v
			}
			b.RPCBackends = workers.Backends()
			return b
		}
	}
	// The policy (#184): the local settings and, for an enrolled NODE, the
	// Coordinator's last policy, both kept in the data directory. If they
	// can't be opened, the API serves Chat Completions only and refuses
	// policy changes.
	pol, err = policy.Open(o.DataDir, link != nil)
	if err != nil {
		logf("WARNING: the policy can't be read, so only Chat Completions is served: %v", err)
		pol = nil
	}
	polForCheck.Store(pol)
	// Without a policy that can be read, an enrolled NODE gets nothing from
	// the internet.
	dl.Internet = func() bool {
		if pol == nil {
			return !enrolled.Load()
		}
		return pol.Effective(time.Now()).ModelSource != policy.SourceCache
	}
	enrolled.Store(link != nil || linkErr != "")
	background.Go(func() { own.enforce(runCtx, eng, logf) })
	// The model that this computer keeps ready for others (#939). Its state is in
	// each heartbeat, so it is there before the first one.
	spare := &standby.Keeper{}
	if link != nil {
		beat := link.Body
		link.Body = func(ctx context.Context) coordlink.Beat {
			b := beat(ctx)
			b.Standby = spare.State()
			return b
		}
		// Models come from the Coordinator first (#617).
		if shelf, err := coordlink.NewModels(link.Enrolment, link.Key); err == nil {
			dl.Coordinator = shelf
		} else {
			logf("WARNING: models can't come from the Coordinator: %v", err)
		}
		link.Policy = pol
		organisation = link.Enrolment.Organisation()
		logf("enrolled with the Coordinator at %s as %s", link.Enrolment.CoordinatorURL, link.Enrolment.NodeKey)
		background.Go(func() {
			defer close(linkDone)
			link.Run(runCtx)
		})
	}
	paused := func() bool { return pol != nil && pol.Effective(time.Now()).PausedUntil != "" }
	if tools != nil {
		tools.Documents.Paused = paused
		background.Go(func() { tools.Documents.Learn(runCtx, logf) })
	}
	// Conversations whose time has come are removed: now, every hour, and
	// when the person has changed the time.
	tidy := make(chan struct{}, 1)
	if chats != nil {
		background.Go(func() { tidyChats(runCtx, chats, tidy, logf) })
	}
	// The memory of a model that nobody uses, or that another program needs,
	// goes back to the computer (#173).
	back := &giveback.Watch{
		Loaded: func() string {
			if eng.Status().State != supervisor.StateRunning {
				return ""
			}
			return eng.Current()
		},
		Unload: func(ctx context.Context) error { _, err := eng.Unload(ctx); return err },
		After: func() time.Duration {
			if spare.State() == standby.Ready {
				return 0 // it waits for the questions of others
			}
			minutes := policy.DefaultUnloadMinutes
			if pol != nil {
				minutes = pol.Effective(time.Now()).UnloadAfterMinutes
			}
			return time.Duration(minutes) * time.Minute
		},
		Paused: paused,
		Check:  eng.Try,
		Logf:   logf,
	}
	// Only where this program chose how much memory stays free: with
	// --llama-arg a model may fill the GPU, and on a GPU worker rpc-server does.
	if !manual && workers == nil {
		back.GPUs = gpus.Get
	}
	// How hot the graphics card may get. On a GPU worker the work of the
	// cluster doesn't come through here, so refusing would cool nothing.
	if workers == nil {
		back.Heat = gpus.Get
		back.Limit = func() int {
			if pol == nil {
				return policy.DefaultTemperature
			}
			return pol.Effective(time.Now()).TemperatureLimit
		}
	}
	background.Go(func() { back.Run(runCtx) })
	// The computer doesn't go to sleep in the middle of an answer or of the
	// download of a model (#173). On a GPU worker the work isn't seen here.
	keeper := &awake.Keeper{
		Busy: func() bool {
			return back.Busy() || slices.ContainsFunc(append(dl.List(), meaningDL.List()...), func(j models.Job) bool { return j.State == models.StateRunning })
		},
		Wanted: func() bool { return pol == nil || pol.Effective(time.Now()).StayAwake },
		Logf:   logf,
	}
	background.Go(func() { keeper.Run(runCtx) })
	// Questions of other people in the organisation (#611). Not on a GPU worker,
	// whose memory belongs to the cluster.
	var others *answering.Worker
	people := &presence.Watch{Look: o.presence, Away: func() time.Duration {
		if pol == nil {
			return presence.DefaultAway
		}
		return time.Duration(pol.Effective(time.Now()).AwayAfterMinutes) * time.Minute
	}}
	if link != nil && workers == nil && pol != nil {
		if work, err := coordlink.NewWork(link.Enrolment, link.Key); err != nil {
			logf("WARNING: this computer can't answer for the organisation: %v", err)
		} else {
			others = &answering.Worker{
				Coordinator: work,
				Asked:       func() bool { return link.Status().Answers },
				Wanted:      func() bool { return pol.Effective(time.Now()).AnswerOthers },
				Free:        func(ours int) bool { return !paused() && back.TooHot() == nil && back.Running() <= ours },
				// Several at once (#944): a connection for each, only on a graphics
				// card, and only while nobody is at the computer.
				More: func() (answering.Coordinator, error) {
					return coordlink.NewWork(link.Enrolment, link.Key)
				},
				Alone: func(ctx context.Context) bool {
					return gpus.Get(ctx).HasOffloadGPU() && !people.Somebody(ctx)
				},
				Size: func(ctx context.Context, model string) answering.Size {
					if back.Loaded() != model {
						return answering.Size{Places: 1}
					}
					base, err := eng.EnsureInstead(ctx, model, model)
					if err != nil {
						return answering.Size{Places: 1}
					}
					return answering.EngineSize(ctx, base, eng.UpstreamKey())
				},
				Model: func(ctx context.Context) (string, string) {
					model := back.Loaded()
					path, err := eng.ModelPath(model)
					if model == "" || err != nil {
						return "", ""
					}
					sum, err := own.digest(ctx, path)
					if err != nil {
						return "", ""
					}
					return model, sum
				},
				Begin: func(ctx context.Context) (func(), error) {
					_, done, err := back.Begin(ctx)
					return done, err
				},
				Engine: func(ctx context.Context, model string) (string, string, error) {
					base, err := eng.Ensure(ctx, model)
					return base, eng.UpstreamKey(), err
				},
				Logf: logf,
			}
			background.Go(func() { others.Run(runCtx) })
			keepReady(spare, others, link, eng, dl, own, back, logf)
			background.Go(func() { spare.Run(runCtx) })
		}
	}
	handler := api.New(api.Deps{
		Begin: back.Begin,
		Token: tok.Token, Version: Version, Engine: eng, Downloads: dl, BaseCtx: runCtx,
		Keys: keys, Conversations: conversations, Policy: pol, Agent: tools, Meaning: meaning,
		ModelAllowed: func(name string) (bool, bool) {
			path, err := eng.ModelPath(name)
			if err != nil {
				return false, false
			}
			return own.isAllowed(path)
		},
		ModelSettings: chosen, Presets: presets,
		SettingsChanged: func() {
			select {
			case tidy <- struct{}{}:
			default: // one that waits is enough
			}
		},
		GPUs: gpus.Get,
		// Only from the Launcher at the computer's own screen (#173).
		Idle: func(idle time.Duration, pid int) {
			if presence.AtTheScreen(pid) {
				people.Report(idle)
			}
		},
		// The memory check without loading (GET /v1/models/fit, #102): for
		// the model asked, replacing the one running now, if any.
		Fit: func(ctx context.Context, model string) (admission.Result, error) {
			path, err := eng.ModelPath(model)
			if err != nil {
				return admission.Result{}, err
			}
			releasing := ""
			if cur := eng.Current(); cur != "" && cur != model && eng.Status().State == supervisor.StateRunning {
				releasing, _ = eng.ModelPath(cur)
			}
			return memCheck.result(ctx, path, releasing), nil
		},
		// Whether this computer can be sold, and why not (issue #214). Read
		// only; the GPUs come from the same cached detection as /v1/gpus.
		Selling: func(ctx context.Context) selling.Decision {
			return selling.Check(ctx, selling.DefaultEnv(), gpus.Get(ctx))
		},
		WireGuard: wireGuardBackend(logf),
		HealthInfo: map[string]any{
			"token_backend": tok.Backend,
			// full, partial (files only), unavailable or off (#190).
			"engine_sandbox":       string(sandboxLevel),
			"service":              o.Service,
			"ready_within_seconds": int(eng.ReadyWithin() / time.Second),
		},
		HealthDynamic: func() map[string]any {
			m := map[string]any{"engine_check": eng.Check()}
			if why := cardUnused.Load(); why != nil {
				m["card_not_used"] = *why // for people (#934)
			}
			if why := back.Why(); why != "" {
				m["model_stopped"] = why // not_used, memory_needed, paused, after_sleep or too_hot
			}
			if hot := back.TooHot(); hot != nil {
				m["too_hot"] = hot // {"degrees", "limit"}
			}
			if pol != nil {
				m["paused_until"] = pol.Effective(time.Now()).PausedUntil // "": not paused
			}
			m["keeps_awake"] = keeper.Holds()
			// The Coordinator link (#181): enrolled or not, and the last
			// heartbeat's result. No secrets.
			if workers != nil {
				m["worker"] = workers.Status()
				if len(workers.Left) > 0 {
					m["worker_cards_left"] = workers.Left // too little RAM for them
				}
				fw := fwGuard.Status()
				fw["rpc_server_stopped"] = workers.Halted()
				m["worker_firewall"] = fw
			}
			if others != nil {
				m["answers_others"] = others.Status()
				m["keeps_ready"] = spare.State()
			}
			if link != nil {
				m["coordinator"] = link.Status()
			} else {
				// On its own, the NODE follows its local setting, 100%
				// Sovereign AI unless the person chose otherwise (#184,
				// #185, ADR-045).
				mode := coordlink.ModeSovereign
				if pol != nil {
					mode = pol.Effective(time.Now()).Mode
				}
				m["coordinator"] = map[string]any{"enrolled": false, "error": linkErr, "operational_mode": mode}
			}
			return m
		},
		Shutdown: cancel,
	})
	ln, err := api.Listen(o.Addr)
	if err != nil {
		return err
	}
	// Downloads that didn't finish the last time. The address is open now,
	// so no other daemon is working in this data directory.
	dl.Recover()
	meaningDL.Recover()
	// Check the engine in the background so the "listening" line is not
	// delayed (a first-run antivirus scan or an emulator can make it slow).
	// It starts once the address is open: a daemon that can't listen
	// stops at once, with nothing left running.
	background.Go(func() {
		if !eng.Preflight(runCtx).OK {
			return
		}
		// Is the graphics card used (#934)? When the engine doesn't say, neither
		// does the NODE: a guess would send people to look for a driver.
		usable, err := eng.Cards(runCtx)
		if err != nil {
			if runCtx.Err() == nil {
				logf("%v", err)
			}
			return
		}
		release, _ := os.ReadFile("/proc/sys/kernel/osrelease")
		if why := cardNotUsed(gpus.Get(runCtx).GPUs, usable, offload, runtime.GOOS, runtime.GOARCH, hostsafety.IsWSL(string(release))); why != "" {
			logf("WARNING: %s", why)
			cardUnused.Store(&why)
		}
	})
	srv := &http.Server{
		Handler:           handler,
		ReadHeaderTimeout: 10 * time.Second,
		IdleTimeout:       120 * time.Second,
		// No WriteTimeout: chat responses are streamed (SSE) and can be long.
	}
	srvErr := make(chan error, 1)
	go func() { srvErr <- srv.Serve(ln) }()

	line, _ := json.Marshal(map[string]string{
		"event": "listening", "addr": ln.Addr().String(), "token_backend": tok.Backend,
	})
	fmt.Fprintln(out, string(line))
	logf("nettrades-node %s listening on %s (token in %s)", Version, ln.Addr(), tok.Backend)

	var result error
	select {
	case <-runCtx.Done():
	case err := <-srvErr:
		if !errors.Is(err, http.ErrServerClosed) {
			result = err
		}
	}
	cancel() // also cancels BaseCtx, so downloads start unwinding now

	// A GPU worker tells its Coordinator it is stopping and gives the work
	// already on rpc-server time to finish, before anything is stopped
	// (drain.go). rpc-server is stopped by the deferred workers.Stop.
	if workers != nil && link != nil {
		workerDrain{
			link: link, linkDone: linkDone, grace: drainGrace(o),
			halted: workers.Halted, logf: logf,
		}.run()
	}

	// Orderly stop, every step bounded:
	//  1. stop accepting connections (Shutdown closes the listener at once)
	//     and, in parallel,
	//  2. stop llama-server, which ends any stream still being proxied, so
	//     Shutdown is not left waiting for a 20-minute generation;
	//  3. give in-flight requests httpDrainBudget, then force-close;
	//  4. give downloads downloadStopBudget to save how far they are; they
	//     are listed as paused when the daemon starts again.
	drainCtx, drainDone := context.WithTimeout(context.Background(), httpDrainBudget)
	defer drainDone()
	httpDone := make(chan error, 1)
	go func() { httpDone <- srv.Shutdown(drainCtx) }()

	engCtx, engDone := context.WithTimeout(context.Background(), engineStopBudget)
	defer engDone()
	if err := eng.Close(engCtx); err != nil && result == nil {
		result = fmt.Errorf("stopping llama-server: %w", err)
	}
	if err := meaning.Close(engCtx); err != nil && result == nil {
		result = fmt.Errorf("stopping the engine of the document search: %w", err)
	}
	if err := <-httpDone; err != nil {
		logf("HTTP drain incomplete (%v); closing remaining connections", err)
		_ = srv.Close()
	}
	if !dl.WaitTimeout(downloadStopBudget) || !meaningDL.WaitTimeout(downloadStopBudget) {
		logf("downloads did not stop within %s", downloadStopBudget)
	}
	logf("nettrades-node stopped")
	return result
}

// startIn is where the programs with tools are started: the person's home,
// when there is one.
func startIn(or string) string {
	if home, err := os.UserHomeDir(); err == nil {
		if at, err := os.Stat(home); err == nil && at.IsDir() {
			return home
		}
	}
	return or
}

// tidyChats removes the saved conversations whose time has come, until ctx ends.
func tidyChats(ctx context.Context, chats *history.Store, now <-chan struct{}, logf func(string, ...any)) {
	every := time.NewTicker(time.Hour)
	defer every.Stop()
	for {
		switch n, err := chats.Tidy(ctx); {
		case ctx.Err() != nil:
			return
		case err != nil:
			logf("WARNING: old conversations could not be deleted, and are tried again in an hour: %v", err)
		case n > 0:
			logf("%d saved conversations were deleted: their time had come", n)
		}
		select {
		case <-ctx.Done():
			return
		case <-every.C:
		case <-now:
		}
	}
}
