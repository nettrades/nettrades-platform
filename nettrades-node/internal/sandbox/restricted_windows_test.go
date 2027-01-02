package sandbox

import (
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"golang.org/x/sys/windows"
)

// The test binary doubles as the program that is confined, as in
// seatbelt_darwin_test.go: the rights are those that Windows gives it.
const helperEnv = "NETTRADES_SANDBOX_TEST_HELPER"

func TestMain(m *testing.M) {
	if os.Getenv(helperEnv) == "" {
		os.Exit(m.Run())
	}
	os.Exit(child(os.Args[1], os.Args[2])) // os.Args: test-binary ACTION ARG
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
	case "listen":
		var l net.Listener
		if l, err = net.Listen("tcp", arg); err == nil {
			l.Close()
		}
	case "through": // a program that it starts has no more rights
		var out []byte
		out, err = exec.Command(os.Args[0], "read", arg).CombinedOutput()
		fmt.Println("the other one:", strings.TrimSpace(string(out)))
	case "env":
		fmt.Println("env", os.Getenv(arg))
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

func run(t *testing.T, p Policy, action, arg string) (bool, string) {
	t.Helper()
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(self, action, arg)
	Wrap(cmd, self, p)
	cmd.Env = append(os.Environ(), helperEnv+"=child")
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

func refused(t *testing.T, p Policy, action, arg string) {
	t.Helper()
	if ok, out := run(t, p, action, arg); ok || !strings.Contains(out, "Access is denied") {
		t.Errorf("%s %s: %s", action, arg, out)
	}
}

func allowed(t *testing.T, p Policy, action, arg string) {
	t.Helper()
	if ok, out := run(t, p, action, arg); !ok {
		t.Errorf("%s %s: %s", action, arg, out)
	}
}

func aFile(t *testing.T, path string) string {
	t.Helper()
	if err := os.WriteFile(path, []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

func theEngine(t *testing.T) (Policy, string) {
	models := t.TempDir()
	self, _ := os.Executable()
	return EnginePolicy(self, models, t.TempDir()), models
}

func TestThisWindowsConfinesTheEngine(t *testing.T) {
	if err := try(); err != nil {
		t.Error(err)
	}
	if got := Detect(true); got != LevelPartial {
		t.Errorf("Detect(true) = %s", got)
	}
	if got := Detect(false); got != LevelOff {
		t.Errorf("Detect(false) = %s", got)
	}
}

func TestTheEngineReadsItsModelsButNotTheHomeFolder(t *testing.T) {
	p, models := theEngine(t)
	model := aFile(t, filepath.Join(models, "m.gguf"))
	secret := aFile(t, filepath.Join(t.TempDir(), "id_ed25519"))
	allowed(t, p, "read", model)
	refused(t, p, "read", secret)
	refused(t, p, "through", secret)
	home, err := os.UserHomeDir()
	if err != nil {
		t.Fatal(err)
	}
	refused(t, p, "list", home)
	// One that came from another folder, with the rights that it had there.
	moved := filepath.Join(models, "moved.gguf")
	if err := os.Rename(secret, moved); err != nil {
		t.Fatal(err)
	}
	allowed(t, p, "read", moved)
	// Another program doesn't get what the engine may read.
	refused(t, AlonePolicy(), "read", model)
	// The person still has all of it.
	if _, err := os.ReadFile(model); err != nil {
		t.Error(err)
	}
}

func TestTheEngineCannotWrite(t *testing.T) {
	p, models := theEngine(t)
	refused(t, p, "write", filepath.Join(models, "new.gguf"))
	refused(t, p, "write", filepath.Join(t.TempDir(), "new"))
	// Every user may write here.
	refused(t, p, "write", filepath.Join(os.Getenv("PUBLIC"), "Documents", "nettrades-test"))
}

// What the driver of the card keeps between two starts (#245).
func TestTheEngineHasOnePlaceToKeepWhatTheDriverBuilt(t *testing.T) {
	t.Setenv(helperEnv, "child")
	data := t.TempDir()
	models, runs := filepath.Join(data, "models"), filepath.Join(data, "run")
	for _, folder := range []string{models, runs} {
		if err := os.Mkdir(folder, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	self, _ := os.Executable()
	p := EnginePolicy(self, models, runs)
	cache := filepath.Join(data, engineCache)
	kept := filepath.Join(cache, "kept")
	allowed(t, p, "write", kept)
	// The next start reads it, also with another folder of models.
	next := EnginePolicy(self, t.TempDir(), runs)
	allowed(t, next, "read", kept)
	// It can't write beside it, and no other program gets in.
	refused(t, p, "write", filepath.Join(runs, "beside"))
	refused(t, p, "write", filepath.Join(data, "beside"))
	refused(t, AlonePolicy(), "read", kept)
	refused(t, AlonePolicy(), "write", kept)
	// The driver is told, and the variables of the NODE are still there.
	cmd := exec.Command(self, "env", "__GL_SHADER_DISK_CACHE_PATH")
	Wrap(cmd, self, p)
	if out, err := cmd.CombinedOutput(); err != nil || !strings.Contains(string(out), "env "+cache) {
		t.Errorf("%v %s", err, out)
	}
}

func TestTheEngineAnswersAndIsTheProcessThatWasStarted(t *testing.T) {
	p, _ := theEngine(t)
	allowed(t, p, "listen", "127.0.0.1:0")
	allowed(t, p, "pid", "")
}

// It gets the variables of the NODE, as it would without fewer rights.
func TestTheEnvironmentIsThatOfTheNode(t *testing.T) {
	t.Setenv(helperEnv, "child")
	p, _ := theEngine(t)
	self, _ := os.Executable()
	cmd := exec.Command(self, "pid", "")
	Wrap(cmd, self, p)
	if out, err := cmd.CombinedOutput(); err != nil || !strings.Contains(string(out), "allowed") {
		t.Errorf("%v %s", err, out)
	}
}

// A program that only works on what it is given: reading a PDF file (#647), or
// the code of a model (#648), which has one folder to write in.
func TestAProgramAloneHasOnlyItsFolder(t *testing.T) {
	p, work := AlonePolicy(), t.TempDir()
	given := aFile(t, filepath.Join(work, "given"))
	refused(t, p, "read", given)
	refused(t, p, "write", filepath.Join(work, "a"))
	p.Write = append(p.Write, work)
	allowed(t, p, "read", given)
	allowed(t, p, "write", filepath.Join(work, "a"))
	refused(t, p, "write", filepath.Join(t.TempDir(), "a"))
	// The NODE reads what the program made, and deletes it.
	if b, err := os.ReadFile(filepath.Join(work, "a")); err != nil || string(b) != "x" {
		t.Errorf("%q %v", b, err)
	}
}

func TestAProgramThatCantBeConfinedDoesntStart(t *testing.T) {
	cmd := exec.Command(filepath.Join(t.TempDir(), "gone.exe"))
	Wrap(cmd, "", Policy{})
	if err := cmd.Start(); err == nil || !strings.Contains(err.Error(), "its rights can't be reduced") {
		t.Errorf("%v", err)
	}
}

// An entry for a path is made once, however often the engine starts.
func TestTheAccessListDoesntGrow(t *testing.T) {
	dir := t.TempDir()
	list := func() string {
		sd, err := windows.GetNamedSecurityInfo(dir, windows.SE_FILE_OBJECT, windows.DACL_SECURITY_INFORMATION)
		if err != nil {
			t.Fatal(err)
		}
		return sd.String()
	}
	before := list()
	var first string
	for range 3 {
		if _, err := allow(dir, mayRead); err != nil {
			t.Fatal(err)
		}
		if first == "" {
			first = list()
		}
	}
	if got := list(); got != first || got == before {
		t.Errorf("before %s\nonce %s\nnow %s", before, first, got)
	}
}
