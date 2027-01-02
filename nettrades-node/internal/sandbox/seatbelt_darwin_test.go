package sandbox

import (
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

// The test binary doubles as the program that is confined, and as sandbox-exec
// itself, as in landlock_linux_test.go: the sandbox of macOS is the real one.
const helperEnv = "NETTRADES_SANDBOX_TEST_HELPER"

func TestMain(m *testing.M) {
	switch os.Getenv(helperEnv) {
	case "":
		os.Exit(m.Run())
	case "sandbox-exec": // os.Args: test-binary sandbox-exec ARGS...
		os.Setenv(helperEnv, "child")
		fmt.Fprintln(os.Stderr, Main(os.Args[2:]))
		os.Exit(70)
	case "child": // os.Args: test-binary ACTION ARG
		os.Exit(child(os.Args[1], os.Args[2]))
	}
}

// child does one thing the engine might try, and reports the result.
func child(action, arg string) int {
	var err error
	switch action {
	case "read":
		_, err = os.ReadFile(arg)
	case "list":
		_, err = os.ReadDir(arg)
	case "write":
		err = os.WriteFile(arg, []byte("x"), 0o600)
	case "connect", "udp":
		network := map[string]string{"connect": "tcp", "udp": "udp"}[action]
		var c net.Conn
		if c, err = net.Dial(network, arg); err == nil {
			_, err = c.Write([]byte("x"))
			c.Close()
		}
	case "listen":
		var l net.Listener
		if l, err = net.Listen("tcp", arg); err == nil {
			l.Close()
		}
	case "exec":
		err = exec.Command(arg).Run()
	case "pid":
		fmt.Println("pid", os.Getpid())
	}
	if err != nil {
		fmt.Println("refused:", err)
		return 1
	}
	fmt.Println("allowed")
	return 0
}

// run starts `test-binary sandbox-exec POLICY -- test-binary ACTION ARG`,
// exactly the shape Wrap gives the engine's command.
func run(t *testing.T, p Policy, action, arg string) (bool, string) {
	t.Helper()
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(self, action, arg)
	Wrap(cmd, self, p)
	cmd.Env = append(os.Environ(), helperEnv+"=sandbox-exec")
	out, err := cmd.CombinedOutput()
	text := strings.TrimSpace(string(out))
	// It has to have begun. A program that can't start would look like one that
	// is refused everything.
	if !strings.Contains(text, "allowed") && !strings.Contains(text, "refused:") {
		t.Fatalf("the program didn't run: %v %s", err, text)
	}
	if action == "pid" && !strings.Contains(text, fmt.Sprintf("pid %d\n", cmd.Process.Pid)) {
		t.Errorf("another process than %d: %s", cmd.Process.Pid, text)
	}
	return err == nil, text
}

func testPolicy(t *testing.T) (Policy, string) {
	models := t.TempDir()
	self, _ := os.Executable()
	return EnginePolicy(self, models, t.TempDir()), models
}

func refused(t *testing.T, p Policy, action, arg string) {
	t.Helper()
	if ok, out := run(t, p, action, arg); ok || !strings.Contains(out, "operation not permitted") {
		t.Errorf("%s %s: %s", action, arg, out)
	}
}

func allowed(t *testing.T, p Policy, action, arg string) {
	t.Helper()
	if ok, out := run(t, p, action, arg); !ok {
		t.Errorf("%s %s: %s", action, arg, out)
	}
}

func TestThisMacConfinesTheEngine(t *testing.T) {
	if got := Detect(true); got != LevelFull {
		t.Errorf("Detect(true) = %s", got)
	}
	if got := Detect(false); got != LevelOff {
		t.Errorf("Detect(false) = %s", got)
	}
}

func TestTheEngineReadsItsModelsButNotTheHomeFolder(t *testing.T) {
	p, models := testPolicy(t)
	model := filepath.Join(models, "m.gguf")
	secret := filepath.Join(t.TempDir(), "id_ed25519")
	for _, f := range []string{model, secret} {
		if err := os.WriteFile(f, []byte("x"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	allowed(t, p, "read", model)
	refused(t, p, "read", secret)
	home, err := os.UserHomeDir()
	if err != nil {
		t.Fatal(err)
	}
	refused(t, p, "list", home)
	refused(t, p, "list", filepath.Join(home, "Library"))
	refused(t, p, "read", "/private/etc/hosts")
}

func TestTheEngineCannotWriteItsModelsOrRunOtherPrograms(t *testing.T) {
	p, models := testPolicy(t)
	refused(t, p, "write", filepath.Join(models, "new.gguf"))
	refused(t, p, "write", filepath.Join(t.TempDir(), "new"))
	refused(t, p, "exec", "/usr/bin/true")
	allowed(t, p, "pid", "") // it is still the process that the supervisor knows
}

func TestTheEngineOnlyBindsItsOwnPortAndCallsNobody(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	free := func() string {
		f, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		return f.Addr().String()
	}
	own, other := free(), free()
	p, _ := testPolicy(t)
	p.BindPort, _ = strconv.Atoi(own[strings.LastIndex(own, ":")+1:])
	allowed(t, p, "listen", own)
	refused(t, p, "listen", other)
	refused(t, p, "connect", l.Addr().String())
	refused(t, p, "udp", "127.0.0.1:53")
}

// A program that only works on what it is given: reading a PDF file (#647), or
// the code of a model (#648), which has one folder to write in.
func TestAProgramAloneHasOnlyItsFolder(t *testing.T) {
	p, work := AlonePolicy(), t.TempDir()
	refused(t, p, "write", filepath.Join(work, "a"))
	refused(t, p, "listen", "127.0.0.1:0")
	p.Write = append(p.Write, work)
	allowed(t, p, "write", filepath.Join(work, "a"))
	refused(t, p, "write", filepath.Join(t.TempDir(), "a"))
}

func TestSandboxExecRefusesABadCommandLine(t *testing.T) {
	for _, args := range [][]string{{"--", "llama-server"}, {"--bind-port", "x", "--", "/usr/bin/true"}, {"--read", "models", "--", "/usr/bin/true"}} {
		if err := Main(args); err == nil {
			t.Fatalf("%q was accepted", args)
		}
	}
}
