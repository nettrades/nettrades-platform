package engine

import (
	"errors"
	"strings"
	"testing"
)

// Loader messages captured from the real bundles in this sandbox.
func TestExplainEngineFailure(t *testing.T) {
	cases := []struct{ out, want string }{
		{"/x/llama-server: /lib/aarch64-linux-gnu/libc.so.6: version `GLIBC_2.38' not found (required by /x/libllama-server-impl.so)", "needs glibc 2.38, which this operating system does not have"},
		{"/x/llama-server: error while loading shared libraries: libssl.so.3: cannot open shared object file: No such file or directory", "install it with the package manager"},
		{"", "exit status 1"},
	}
	for _, c := range cases {
		got := explainEngineFailure("/x/llama-server", c.out, errors.New("exit status 1"))
		if !strings.Contains(got, c.want) || !strings.HasPrefix(got, "llama-server does not start: ") {
			t.Errorf("%q -> %q", c.out, got)
		}
	}
}

type exitErr int

func (e exitErr) Error() string { return "exit status" }
func (e exitErr) ExitCode() int { return int(e) }

func TestExplainWindowsMissingDLL(t *testing.T) {
	// Windows reports a missing DLL only through the exit code 0xC0000135.
	got := explainEngineFailure(`C:\\Program Files\\NETTRADES\\Node\\llama-server.exe`, "", exitErr(int(int32(-1073741515))))
	if !strings.Contains(got, "STATUS_DLL_NOT_FOUND") || !strings.Contains(got, "vcruntime140.dll") {
		t.Errorf("got %q", got)
	}
	got = explainEngineFailure("x", "", exitErr(0xC0000135))
	if !strings.Contains(got, "STATUS_DLL_NOT_FOUND") {
		t.Errorf("unsigned form: %q", got)
	}
}
