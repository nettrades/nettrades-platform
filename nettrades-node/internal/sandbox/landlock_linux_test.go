//go:build linux

package sandbox

import (
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"runtime"
	"strings"
	"testing"
	"unsafe"

	"golang.org/x/sys/unix"
)

// The test binary doubles as the program sandbox-exec runs, and as
// sandbox-exec itself, so the real mechanism is tested: a restriction can't
// be undone, so it is only ever applied in a child process.
const helperEnv = "NETTRADES_SANDBOX_TEST_HELPER"

func TestMain(m *testing.M) {
	switch os.Getenv(helperEnv) {
	case "":
		os.Exit(m.Run())
	case "sandbox-exec": // os.Args: test-binary sandbox-exec ARGS...
		os.Setenv(helperEnv, "child")
		err := Main(os.Args[2:])
		fmt.Fprintln(os.Stderr, err)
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
	case "write":
		err = os.WriteFile(arg, []byte("x"), 0o600)
	case "thread-name": // as NVIDIA's CUDA library does it
		runtime.LockOSThread()
		err = os.WriteFile(fmt.Sprintf("/proc/self/task/%d/comm", unix.Gettid()), []byte("cuda"), 0o600)
	case "connect":
		var c net.Conn
		if c, err = net.Dial("tcp", arg); err == nil {
			c.Close()
		}
	case "listen":
		var l net.Listener
		if l, err = net.Listen("tcp", "127.0.0.1:"+arg); err == nil {
			l.Close()
		}
	case "exec":
		err = exec.Command(arg).Run()
	case "socket": // arg: mptcp, udp, udp6 or tcp
		kind := map[string][3]int{
			"mptcp": {unix.AF_INET, unix.SOCK_STREAM, unix.IPPROTO_MPTCP},
			"udp":   {unix.AF_INET, unix.SOCK_DGRAM, 0},
			"udp6":  {unix.AF_INET6, unix.SOCK_DGRAM, unix.IPPROTO_UDP},
			"tcp":   {unix.AF_INET, unix.SOCK_STREAM | unix.SOCK_CLOEXEC, 0},
		}[arg]
		var fd int
		if fd, err = unix.Socket(kind[0], kind[1], kind[2]); err == nil {
			unix.Close(fd)
		}
	case "io_uring":
		var params [120]byte // struct io_uring_params
		r, _, errno := unix.Syscall(unix.SYS_IO_URING_SETUP, 1, uintptr(unsafe.Pointer(&params[0])), 0)
		if errno != 0 {
			err = errno
		} else {
			unix.Close(int(r))
		}
	}
	if err != nil {
		fmt.Println("refused:", err)
		return 1
	}
	fmt.Println("allowed")
	return 0
}

func needLandlock(t *testing.T, min int) int {
	t.Helper()
	abi := ABI()
	if abi < min {
		t.Skipf("this kernel has Landlock ABI %d; the test needs %d", abi, min)
	}
	return abi
}

// run starts `test-binary sandbox-exec POLICY -- test-binary ACTION ARG`,
// exactly the shape Wrap gives the engine's command.
func run(t *testing.T, p Policy, action, arg string) (bool, string) {
	t.Helper()
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	inner := exec.Command(self, action, arg)
	wrap(inner, self, p)
	if inner.Args[1] != Command {
		t.Fatalf("wrap did not insert %s: %q", Command, inner.Args)
	}
	cmd := exec.Command(self, inner.Args[1:]...)
	cmd.Env = append(os.Environ(), helperEnv+"=sandbox-exec")
	out, err := cmd.CombinedOutput()
	text := strings.TrimSpace(string(out))
	if ee, ok := err.(*exec.ExitError); ok && ee.ExitCode() == 70 {
		t.Fatalf("sandbox-exec failed: %s", text)
	}
	return err == nil, text
}

// testPolicy is the engine's policy, with a temporary folder as the models
// folder.
func testPolicy(t *testing.T) (Policy, string) {
	models := t.TempDir()
	self, _ := os.Executable()
	p := EnginePolicy(self, models, t.TempDir())
	return p, models
}

// Acceptance (#190): the engine can't read a file outside the allowed paths,
// such as a key in ~/.ssh, and can read its models.
func TestTheEngineReadsItsModelsButNotTheHomeFolder(t *testing.T) {
	needLandlock(t, 1)
	p, models := testPolicy(t)
	model := filepath.Join(models, "m.gguf")
	if err := os.WriteFile(model, []byte("GGUF"), 0o600); err != nil {
		t.Fatal(err)
	}
	ssh := filepath.Join(t.TempDir(), ".ssh")
	os.Mkdir(ssh, 0o700)
	key := filepath.Join(ssh, "id_ed25519")
	if err := os.WriteFile(key, []byte("private"), 0o600); err != nil {
		t.Fatal(err)
	}
	if ok, out := run(t, p, "read", model); !ok {
		t.Errorf("the engine could not read its model: %s", out)
	}
	if ok, out := run(t, p, "read", key); ok || !strings.Contains(out, "permission denied") {
		t.Errorf("the engine read a file outside the allowed paths: %s", out)
	}
	// The real home folder too, when there is something to read in it.
	if home, err := os.UserHomeDir(); err == nil {
		for _, f := range []string{".bashrc", ".profile"} {
			if _, err := os.Stat(filepath.Join(home, f)); err == nil {
				if ok, out := run(t, p, "read", filepath.Join(home, f)); ok {
					t.Errorf("the engine read ~/%s: %s", f, out)
				}
				break
			}
		}
	}
}

func TestTheEngineCannotWriteItsModelsOrRunOtherPrograms(t *testing.T) {
	needLandlock(t, 1)
	p, models := testPolicy(t)
	if ok, out := run(t, p, "write", filepath.Join(models, "new.gguf")); ok {
		t.Errorf("the engine wrote into the models folder: %s", out)
	}
	if ok, out := run(t, p, "write", "/dev/shm/nettrades-sandbox-test"); !ok {
		t.Errorf("the engine could not use /dev/shm: %s", out)
	}
	os.Remove("/dev/shm/nettrades-sandbox-test")
	for _, sh := range []string{"/bin/sh", "/usr/bin/sh"} {
		if _, err := os.Stat(sh); err == nil {
			if ok, out := run(t, p, "exec", sh); ok {
				t.Errorf("the engine ran %s: %s", sh, out)
			}
			break
		}
	}
}

// NVIDIA's CUDA library names the thread it starts, and finds no GPU when it
// can't. Nothing else of the engine's process can be written.
func TestTheEngineMayNameItsThreads(t *testing.T) {
	needLandlock(t, 1)
	p, _ := testPolicy(t)
	if ok, out := run(t, p, "thread-name", ""); !ok {
		t.Errorf("a thread's name: %s", out)
	}
	for _, f := range []string{"/proc/self/comm", "/proc/self/oom_score_adj"} {
		if ok, out := run(t, p, "write", f); ok || !strings.Contains(out, "permission denied") {
			t.Errorf("%s: %s", f, out)
		}
	}
}

// Acceptance (#190): at the full level, an outgoing connection is refused,
// and the engine can still bind its own port, and only that port.
func TestAtTheFullLevelTheEngineOnlyBindsItsOwnPort(t *testing.T) {
	needLandlock(t, 4)
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			c.Close()
		}
	}()
	own := freePort(t)
	other := freePort(t)
	p, _ := testPolicy(t)
	p.BindPort = own

	// Unrestricted, the connection works: the refusal below is the sandbox.
	if c, err := net.Dial("tcp", l.Addr().String()); err != nil {
		t.Fatalf("the test listener is not reachable: %v", err)
	} else {
		c.Close()
	}
	if ok, out := run(t, p, "connect", l.Addr().String()); ok || !strings.Contains(out, "permission denied") {
		t.Errorf("the engine made an outgoing connection: %s", out)
	}
	if ok, out := run(t, p, "listen", strconv.Itoa(own)); !ok {
		t.Errorf("the engine could not bind its own port %d: %s", own, out)
	}
	if ok, out := run(t, p, "listen", strconv.Itoa(other)); ok {
		t.Errorf("the engine bound port %d, which is not its own: %s", other, out)
	}
}

// The engine may open plain TCP sockets only: Landlock's network rules
// cover TCP, so every other Internet socket (Multipath TCP, UDP) is refused
// by the socket filter, and so is io_uring, which can open sockets without
// the socket() system call. Refused means EACCES, not "not supported".
func TestTheEngineOpensNoInternetSocketButPlainTCP(t *testing.T) {
	needLandlock(t, 1)
	if !socketFilterSupported() {
		t.Skip("no socket filter on this architecture or kernel")
	}
	p, _ := testPolicy(t)
	if ok, out := run(t, p, "socket", "tcp"); !ok {
		t.Errorf("the engine could not open a TCP socket: %s", out)
	}
	for _, kind := range []string{"mptcp", "udp", "udp6"} {
		if ok, out := run(t, p, "socket", kind); ok || !strings.Contains(out, "permission denied") {
			t.Errorf("%s socket: %s", kind, out)
		}
	}
	if ok, out := run(t, p, "io_uring", "-"); ok || !strings.Contains(out, "permission denied") {
		t.Errorf("io_uring: %s", out)
	}
}

// A program given by a relative path, or a policy that does not parse,
// is refused before anything runs.
func TestSandboxExecRefusesABadCommandLine(t *testing.T) {
	if err := Main([]string{"--", "llama-server"}); err == nil {
		t.Fatal("ran a program by a relative path")
	}
	if err := Main([]string{"--bind-port", "x", "--", "/bin/true"}); err == nil {
		t.Fatal("accepted a bad port")
	}
}

func TestTheLevelOnThisKernel(t *testing.T) {
	abi := ABI()
	t.Logf("Landlock ABI %d: engine_sandbox = %s", abi, Detect(true))
	if got := Detect(false); got != LevelOff {
		t.Fatalf("Detect(false) = %s", got)
	}
}

func freePort(t *testing.T) int {
	t.Helper()
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	return l.Addr().(*net.TCPAddr).Port
}
