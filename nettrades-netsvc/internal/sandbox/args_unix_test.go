//go:build !windows

package sandbox

import (
	"os/exec"
	"reflect"
	"testing"
)

// These use Unix paths: sandbox-exec runs only on Linux, and a path such as
// /engine/llama-server is not absolute on Windows.

func TestPolicyRoundTripsThroughTheCommandLine(t *testing.T) {
	p := Policy{
		Read:     []string{"/models", "/engine"},
		Write:    []string{"/dev/shm"},
		Exec:     []string{"/lib64/ld-linux-x86-64.so.2"},
		BindPort: 4321,
	}
	args := append(p.args(), "--", "/engine/llama-server", "--port", "4321")
	got, argv, err := ParseArgs(args)
	if err != nil {
		t.Fatal(err)
	}
	want := p
	want.Exec = append(want.Exec, "/engine/llama-server")
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("policy = %+v, want %+v", got, want)
	}
	if !reflect.DeepEqual(argv, []string{"/engine/llama-server", "--port", "4321"}) {
		t.Fatalf("argv = %v", argv)
	}
}

func TestParseArgsRefusesWhatItCannotTrust(t *testing.T) {
	for _, args := range [][]string{
		{"--read", "/a"},                        // no --
		{"--read", "/a", "--"},                  // no program
		{"--", "llama-server"},                  // relative program: PATH lookup
		{"--bind-port", "0", "--", "/bin/true"}, // port 0 would allow any port
		{"--bind-port", "70000", "--", "/bin/true"},
		{"--bogus", "x", "--", "/bin/true"},
		{"--read"},
	} {
		if _, _, err := ParseArgs(args); err == nil {
			t.Errorf("ParseArgs(%q) accepted it", args)
		}
	}
}

// The supervisor swaps models by replacing the argument list, and each swap
// picks a new port: the wrapper must take the port from the arguments each
// time, and keep the engine as the program that is finally run.
func TestWrapRunsTheEngineThroughSandboxExec(t *testing.T) {
	cmd := exec.Command("/engine/llama-server", "--model", "/models/m.gguf", "--port", "5555")
	wrap(cmd, "/opt/nettrades-netsvc", Policy{Read: []string{"/models"}})
	want := []string{
		"/opt/nettrades-netsvc", Command,
		"--read", "/models", "--bind-port", "5555",
		"--", "/engine/llama-server", "--model", "/models/m.gguf", "--port", "5555",
	}
	if cmd.Path != "/opt/nettrades-netsvc" || !reflect.DeepEqual(cmd.Args, want) {
		t.Fatalf("wrapped to %s %q\nwant %q", cmd.Path, cmd.Args, want)
	}
	p, argv, err := ParseArgs(cmd.Args[2:])
	if err != nil || p.BindPort != 5555 || argv[0] != "/engine/llama-server" {
		t.Fatalf("wrapped command does not parse back: %+v %v %v", p, argv, err)
	}
}
