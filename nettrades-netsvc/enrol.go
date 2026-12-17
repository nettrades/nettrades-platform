// =============================================================================
// FILE: nettrades-netsvc/enrol.go
// PURPOSE:
//
//	`nettrades-node enrol`: enrols this NODE with a Coordinator (#181,
//	protocol #167), and the Coordinator link that `run` starts when the
//	NODE is enrolled (signed heartbeats, internal/coordlink).
//
//	The enrolment token is read from a file or from standard input, never
//	from the command line, where other accounts could read it in the
//	process list (#189). It is used once and not stored.
//
//	Files in the data directory:
//	  node-identity.key (.dpapi on Windows)  the NODE's private key
//	  coordinator.json                        the enrolment (no secrets)
//
// =============================================================================
package main

import (
	"bufio"
	"context"
	"crypto/ed25519"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/rpcfw"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/worker"
)

// enrolmentFile is where the enrolment is kept in the data directory.
const enrolmentFile = "coordinator.json"

type enrolOptions struct {
	Coordinator string
	TokenFile   string // "-" means standard input
	DataDir     string
	Hostname    string
	Force       bool
}

func parseEnrolArgs(args []string) (enrolOptions, error) {
	var o enrolOptions
	fs := flag.NewFlagSet("enrol", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	fs.StringVar(&o.Coordinator, "coordinator", "", "the Coordinator's address, for example https://coordinator.example.com")
	fs.StringVar(&o.TokenFile, "token-file", "-", "file holding the enrolment token; - reads it from standard input")
	fs.StringVar(&o.DataDir, "data-dir", "", "data directory (default: the daemon's)")
	fs.StringVar(&o.Hostname, "hostname", "", "name shown on the Coordinator (default: this computer's name)")
	fs.BoolVar(&o.Force, "force", false, "enrol again, replacing the saved enrolment")
	if err := fs.Parse(args); err != nil {
		return o, err
	}
	if fs.NArg() != 0 {
		return o, fmt.Errorf("unexpected arguments: %v (the token is read from --token-file or standard input, never from the command line)", fs.Args())
	}
	if o.Coordinator == "" {
		return o, errors.New("--coordinator is required")
	}
	if o.DataDir == "" {
		o.DataDir = defaultDataDir()
	}
	if o.Hostname == "" {
		o.Hostname, _ = os.Hostname()
	}
	return o, nil
}

func enrolCmd(args []string, stdin io.Reader, stdout io.Writer) int {
	o, err := parseEnrolArgs(args)
	if err != nil {
		fmt.Fprintln(os.Stderr, "enrol:", err)
		return 2
	}
	e, err := enrol(context.Background(), o, stdin, nil)
	if err != nil {
		fmt.Fprintln(os.Stderr, "enrol:", err)
		return 1
	}
	line, _ := json.Marshal(map[string]string{"event": "enrolled", "node_key": e.NodeKey, "coordinator": e.CoordinatorURL})
	fmt.Fprintln(stdout, string(line))
	return 0
}

// enrol does the work of `enrol`; client nil means a client with a timeout.
func enrol(ctx context.Context, o enrolOptions, stdin io.Reader, client *http.Client) (coordlink.Enrolment, error) {
	path := filepath.Join(o.DataDir, enrolmentFile)
	if _, err := coordlink.LoadEnrolment(path); err == nil && !o.Force {
		return coordlink.Enrolment{}, fmt.Errorf("this NODE is already enrolled (%s); use --force to enrol again", path)
	}
	token, err := readEnrolToken(o.TokenFile, stdin)
	if err != nil {
		return coordlink.Enrolment{}, err
	}
	id, err := coordlink.LoadOrCreateIdentity(o.DataDir)
	if err != nil {
		return coordlink.Enrolment{}, err
	}
	if client == nil {
		client = &http.Client{Timeout: 30 * time.Second}
	}
	e, err := coordlink.Enrol(ctx, client, o.Coordinator, token, o.Hostname, id.Key.Public().(ed25519.PublicKey))
	if err != nil {
		return coordlink.Enrolment{}, err
	}
	if err := coordlink.SaveEnrolment(path, e); err != nil {
		return coordlink.Enrolment{}, err
	}
	return e, nil
}

// readEnrolToken reads the first line of the token file (or standard
// input), at most 1 KiB.
func readEnrolToken(file string, stdin io.Reader) (string, error) {
	var r io.Reader = stdin
	if file != "-" {
		f, err := os.Open(file)
		if err != nil {
			return "", fmt.Errorf("enrolment token: %w", err)
		}
		defer f.Close()
		r = f
	}
	line, err := bufio.NewReader(io.LimitReader(r, 1024)).ReadString('\n')
	if err != nil && !errors.Is(err, io.EOF) {
		return "", fmt.Errorf("enrolment token: %w", err)
	}
	t := strings.TrimSpace(line)
	if t == "" {
		return "", errors.New("enrolment token: empty (give it in --token-file or on standard input)")
	}
	return t, nil
}

// coordinatorLink returns the heartbeat sender for an enrolled NODE, or nil
// when the NODE isn't enrolled. An enrolment that can't be read, or a key
// that had to be replaced, is an error: the NODE then runs on its own, and
// the log says to enrol again.
func coordinatorLink(dataDir string, gpus func(context.Context) gpu.Result, logf func(string, ...any)) (*coordlink.Heartbeater, error) {
	e, err := coordlink.LoadEnrolment(filepath.Join(dataDir, enrolmentFile))
	if errors.Is(err, coordlink.ErrNotEnrolled) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	id, err := coordlink.LoadOrCreateIdentity(dataDir)
	if err != nil {
		return nil, err
	}
	if id.Created {
		return nil, errors.New("the NODE's key was missing or corrupt and has been replaced; enrol again with `nettrades-node enrol --force`")
	}
	return &coordlink.Heartbeater{
		Enrolment: e,
		Key:       id.Key,
		Client:    &http.Client{Timeout: 15 * time.Second},
		Body: func(ctx context.Context) coordlink.Beat {
			return coordlink.BeatFromGPUs(gpus(ctx))
		},
		Logf: logf,
	}, nil
}

// startWorkers plans and starts the GPU worker's rpc-server processes.
func startWorkers(ctx context.Context, o options, g gpu.Result, logf func(string, ...any)) (*worker.Workers, error) {
	procs, err := worker.Plan(worker.Config{Bin: o.RPCBin, Host: o.RPCHost, BasePort: o.RPCPort, GPUs: g.GPUs})
	if err != nil {
		return nil, err
	}
	// #196: rpc-server has no authentication, so it starts only on a
	// private (LAN or WireGuard) address, behind a firewall rule that
	// admits the Coordinator alone (firewall.go, internal/rpcfw).
	host, err := netip.ParseAddr(o.RPCHost)
	if err != nil {
		return nil, err
	}
	if err := rpcfw.CheckPrivate("rpc-server", host); err != nil {
		return nil, err
	}
	allow, err := workerAllow(o)
	if err != nil {
		return nil, err
	}
	if err := rpcfw.CheckPrivate("Coordinator", allow); err != nil {
		return nil, err
	}
	if err := firewallCheck(ctx, allow, o.RPCPort, len(procs)); err != nil {
		return nil, fmt.Errorf("%w\nrpc-server is not started without it. As root, run:\n  nettrades-netsvc firewall apply --allow %s --rpc-port %d --persist",
			err, allow, o.RPCPort)
	}
	prepare, err := worker.AccountFor(o.RPCAccount)
	if err != nil {
		return nil, err
	}
	return worker.Start(ctx, o.RPCBin, o.RPCHost, procs, prepare, log.Writer(), logf)
}
