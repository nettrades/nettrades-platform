package svcreg

import (
	"encoding/xml"
	"strings"
	"testing"
)

func TestSystemdUnit(t *testing.T) {
	u, err := SystemdUnit("/opt/NETTRADES Node/nettrades-node", []string{"run", "--data-dir", `/home/a b/"x"`, "--p", "50%$"})
	if err != nil {
		t.Fatal(err)
	}
	want := `ExecStart="/opt/NETTRADES Node/nettrades-node" "run" "--data-dir" "/home/a b/\"x\"" "--p" "50%%$$"`
	if !strings.Contains(u, want) {
		t.Errorf("ExecStart wrong:\n%s", u)
	}
	for _, must := range []string{"[Unit]", "[Service]", "[Install]", "Restart=on-failure", "WantedBy=default.target", "TimeoutStopSec=30",
		"KillMode=mixed", "UMask=0077", "NoNewPrivileges=yes", "RestrictSUIDSGID=yes", "LockPersonality=yes"} {
		if !strings.Contains(u, must) {
			t.Errorf("missing %q", must)
		}
	}
}

func TestNoNamespaceDirectives(t *testing.T) {
	u, _ := SystemdUnit("/bin/x", nil)
	for _, l := range strings.Split(u, "\n") {
		if strings.HasPrefix(l, "#") {
			continue
		}
		for _, bad := range []string{"PrivateUsers=", "ProtectHome=", "ProtectSystem=", "PrivateTmp=", "PrivateDevices=", "MemoryDenyWriteExecute="} {
			if strings.HasPrefix(l, bad) {
				t.Errorf("%s breaks GPU access in a user unit (see svcreg header)", l)
			}
		}
	}
}

func TestInjectionRefused(t *testing.T) {
	for _, bad := range []string{"a\nExecStartPre=/bin/evil", "a\rb", "a\x00b", "a\tb"} {
		if _, err := SystemdUnit("/bin/x", []string{bad}); err == nil {
			t.Errorf("systemd: %q must be refused", bad)
		}
		if _, err := LaunchdPlist("/bin/x", []string{bad}, "/tmp/l"); err == nil {
			t.Errorf("launchd: %q must be refused", bad)
		}
	}
	if _, err := SystemdUnit("relative/path", nil); err == nil {
		t.Error("relative executable must be refused")
	}
	if _, err := LaunchdPlist("/bin/x", nil, "/tmp/l\nx"); err == nil {
		t.Error("control char in log path must be refused")
	}
}

func TestLaunchdPlistIsValidXMLAndEscapes(t *testing.T) {
	p, err := LaunchdPlist("/Applications/NETTRADES & Co/node", []string{"run", "--x=<y>"}, "/tmp/a&b.log")
	if err != nil {
		t.Fatal(err)
	}
	var v struct{ XMLName xml.Name }
	if err := xml.Unmarshal([]byte(stripDoctype(p)), &v); err != nil {
		t.Fatalf("plist is not well-formed XML: %v\n%s", err, p)
	}
	for _, must := range []string{"<string>ai.nettrades.node</string>", "&amp;", "&lt;y&gt;", "<key>KeepAlive</key>", "<key>RunAtLoad</key>"} {
		if !strings.Contains(p, must) {
			t.Errorf("missing %q in\n%s", must, p)
		}
	}
}

func stripDoctype(s string) string {
	i := strings.Index(s, "<!DOCTYPE")
	j := strings.Index(s[i:], ">")
	return s[:i] + s[i+j+1:]
}
