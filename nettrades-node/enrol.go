// =============================================================================
// FILE: nettrades-node/enrol.go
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
	"crypto/x509"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/worker"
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
	e, err := enrol(context.Background(), o, stdin)
	if err != nil {
		fmt.Fprintln(os.Stderr, "enrol:", err)
		return 1
	}
	out := map[string]string{"event": "enrolled", "node_key": e.NodeKey, "coordinator": e.CoordinatorURL}
	if ca, err := e.Authority(); err == nil {
		// The authority's fingerprint, to compare with the ca_pin the
		// Coordinator showed when it made the token.
		out["ca_pin"] = coordlink.Pin(ca)
	}
	line, _ := json.Marshal(out)
	fmt.Fprintln(stdout, string(line))
	return 0
}

// enrol does the work of `enrol`. The token is a join token
// ("nte2.<token>.<authority>", #192), which carries the Coordinator's NODE
// authority; a bare token is enough only for a Coordinator on this computer
// (http to loopback).
func enrol(ctx context.Context, o enrolOptions, stdin io.Reader) (coordlink.Enrolment, error) {
	path := filepath.Join(o.DataDir, enrolmentFile)
	if _, err := coordlink.LoadEnrolment(path); err == nil && !o.Force {
		return coordlink.Enrolment{}, fmt.Errorf("this NODE is already enrolled (%s); use --force to enrol again", path)
	}
	token, err := readEnrolToken(o.TokenFile, stdin)
	if err != nil {
		return coordlink.Enrolment{}, err
	}
	var ca *x509.Certificate
	if strings.HasPrefix(token, "nte1.") || strings.HasPrefix(token, "nte2.") || strings.HasPrefix(o.Coordinator, "https://") {
		// A join token is never sent as a bare token: a malformed one is
		// an error here, not a request to the Coordinator.
		if token, ca, err = coordlink.ParseJoinToken(token); err != nil {
			return coordlink.Enrolment{}, fmt.Errorf("%w: use the join token (nte2.…) the Coordinator gave", err)
		}
	}
	id, err := coordlink.LoadOrCreateIdentity(o.DataDir)
	if err != nil {
		return coordlink.Enrolment{}, err
	}
	e, err := coordlink.Enrol(ctx, o.Coordinator, token, ca, o.Hostname, id.Key.Public().(ed25519.PublicKey))
	if err != nil {
		return coordlink.Enrolment{}, err
	}
	if err := coordlink.SaveEnrolment(path, e); err != nil {
		return coordlink.Enrolment{}, err
	}
	return e, nil
}

// maxEnrolToken is the longest token line read. A join token carries the
// Coordinator's authority certificate, about 600 characters.
const maxEnrolToken = 4096

// readEnrolToken reads the first line of the token file (or standard
// input), at most maxEnrolToken bytes; a longer line is refused, never cut.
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
	line, err := bufio.NewReader(io.LimitReader(r, maxEnrolToken+1)).ReadString('\n')
	if err != nil && !errors.Is(err, io.EOF) {
		return "", fmt.Errorf("enrolment token: %w", err)
	}
	if len(strings.TrimRight(line, "\r\n")) > maxEnrolToken {
		return "", fmt.Errorf("enrolment token: longer than %d bytes, so not a NETTRADES token", maxEnrolToken)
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
	path := filepath.Join(dataDir, enrolmentFile)
	e, err := coordlink.LoadEnrolment(path)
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
	e = e.RememberIn(path)
	client, err := coordlink.ClientFor(e, 15*time.Second)
	if err != nil {
		return nil, err
	}
	return &coordlink.Heartbeater{
		Enrolment: e,
		Key:       id.Key,
		Client:    client,
		Body: func(ctx context.Context) coordlink.Beat {
			return coordlink.BeatFromGPUs(gpus(ctx))
		},
		Logf: logf,
	}, nil
}

// startWorkers plans and starts the GPU worker's rpc-server processes.
func startWorkers(ctx context.Context, o options, g gpu.Result, logf func(string, ...any)) (*worker.Workers, error) {
	// The address and the port first: a wrong one is refused before anything
	// runs. Then rpc-server names its graphics cards, which opens no port.
	if _, err := worker.Plan(worker.Config{Bin: o.RPCBin, Host: o.RPCHost, BasePort: o.RPCPort}); err != nil {
		return nil, err
	}
	prepare, err := worker.AccountFor(o.RPCAccount)
	if err != nil {
		return nil, err
	}
	devs, err := worker.Find(ctx, o.RPCBin, prepare, g.GPUs)
	if err != nil {
		return nil, err
	}
	// Each process takes memory of the computer too, not only of its card (#943).
	devs, without := worker.FitMemory(devs, hostsafety.TotalRAM())
	var left []string
	for _, d := range without {
		left = append(left, d.ID+" "+d.Name)
	}
	if len(left) > 0 {
		logf("WARNING: this computer has too little memory of its own (RAM) for a process for every graphics card, so these do nothing: %s", strings.Join(left, ", "))
	}
	procs, err := worker.Plan(worker.Config{Bin: o.RPCBin, Host: o.RPCHost, BasePort: o.RPCPort, Devices: devs, GPUs: g.GPUs})
	if err != nil {
		return nil, err
	}
	// #196: rpc-server has no authentication, so it starts only on a
	// private (LAN or WireGuard) address, behind a firewall rule that
	// admits the Coordinator alone (checkWorkerNetwork in firewall.go).
	if err := checkWorkerNetwork(ctx, o, len(procs)); err != nil {
		return nil, err
	}
	// The parts of models that the workers keep (#943). The installer names the
	// folder. Without one, or without room, each start of a cluster sends them.
	var cache *worker.Cache
	if home := os.Getenv("LLAMA_CACHE"); home != "" && o.RPCCache {
		if cache, err = worker.OpenCache(home, o.DataDir, worker.CacheLimit(procs), models.FreeBytes, logf); err != nil {
			logf("WARNING: %v", err)
		}
	}
	w, err := worker.Start(ctx, o.RPCBin, o.RPCHost, procs, prepare, cache, log.Writer(), logf)
	if err != nil {
		return nil, err
	}
	w.Left, w.Cache = left, cache
	return w, nil
}
