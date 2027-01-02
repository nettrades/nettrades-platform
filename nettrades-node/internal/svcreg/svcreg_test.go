package svcreg

import (
	"encoding/json"
	"encoding/xml"
	"os"
	"strings"
	"testing"
)

func TestSystemdUnit(t *testing.T) {
	u, err := SystemdUnit("/opt/NETTRADES Node/nettrades-node", []string{"run", "--data-dir", `/home/a b/"x"`, "--p", "50%$"}, 0)
	if err != nil {
		t.Fatal(err)
	}
	want := `ExecStart="/opt/NETTRADES Node/nettrades-node" "run" "--data-dir" "/home/a b/\"x\"" "--p" "50%%$$"`
	if !strings.Contains(u, want) {
		t.Errorf("ExecStart wrong:\n%s", u)
	}
	for _, must := range []string{"[Unit]", "[Service]", "[Install]", "Restart=on-failure", "WantedBy=default.target", "TimeoutStopSec=90",
		"KillMode=mixed", "UMask=0077", "NoNewPrivileges=yes", "RestrictSUIDSGID=yes", "LockPersonality=yes"} {
		if !strings.Contains(u, must) {
			t.Errorf("missing %q", must)
		}
	}
}

func TestNoNamespaceDirectives(t *testing.T) {
	u, _ := SystemdUnit("/bin/x", nil, 0)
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
		if _, err := SystemdUnit("/bin/x", []string{bad}, 0); err == nil {
			t.Errorf("systemd: %q must be refused", bad)
		}
		if _, err := LaunchdPlist("/bin/x", []string{bad}, "/tmp/l"); err == nil {
			t.Errorf("launchd: %q must be refused", bad)
		}
	}
	if _, err := SystemdUnit("relative/path", nil, 0); err == nil {
		t.Error("relative executable must be refused")
	}
	if _, err := LaunchdPlist("/bin/x", nil, "/tmp/l\nx"); err == nil {
		t.Error("control char in log path must be refused")
	}
}

// macOS asks for the local network in the name of the app that is named here.
func TestTheLaunchAgentBelongsToTheLauncher(t *testing.T) {
	p, err := LaunchdPlist("/bin/x", nil, "/tmp/l")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(p, "<key>AssociatedBundleIdentifiers</key>\n\t<string>"+LauncherBundle+"</string>") {
		t.Errorf("it names no app:\n%s", p)
	}
	b, err := os.ReadFile("../../../launcher/package.json")
	if err != nil {
		t.Fatal(err)
	}
	var launcher struct {
		Build struct {
			AppID string `json:"appId"`
			Mac   struct {
				ExtendInfo map[string]string `json:"extendInfo"`
			} `json:"mac"`
		} `json:"build"`
	}
	if err := json.Unmarshal(b, &launcher); err != nil {
		t.Fatal(err)
	}
	if launcher.Build.AppID != LauncherBundle {
		t.Errorf("the Launcher is %q", launcher.Build.AppID)
	}
	if launcher.Build.Mac.ExtendInfo["NSLocalNetworkUsageDescription"] == "" {
		t.Error("the Launcher doesn't say why it needs the local network")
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

// Host safety (issue #171): the unit marks the Node to be stopped before the
// desktop when memory runs out, and caps its memory when the cap is known.
func TestSystemdUnitMemoryLimits(t *testing.T) {
	u, err := SystemdUnit("/bin/x", nil, 12<<30)
	if err != nil {
		t.Fatal(err)
	}
	for _, must := range []string{"\nOOMScoreAdjust=500\n", "\nMemoryMax=12884901888\n"} {
		if !strings.Contains(u, must) {
			t.Errorf("unit missing %q:\n%s", strings.TrimSpace(must), u)
		}
	}
	u, _ = SystemdUnit("/bin/x", nil, 0)
	if strings.Contains(u, "MemoryMax=") {
		t.Error("an unknown memory cap (0) must leave MemoryMax= out")
	}
	if !strings.Contains(u, "\nOOMScoreAdjust=500\n") {
		t.Error("OOMScoreAdjust=500 must be set even without a memory cap")
	}
}

// A GPU worker that is stopping tells its Coordinator and gives the work
// already on rpc-server up to 30 seconds to finish (--drain-seconds), before
// the usual stop. The service managers must allow for that: systemd's
// default is 90 s, but launchd kills a LaunchAgent after 20 s unless
// ExitTimeOut says otherwise.
func TestServicesAllowTimeForAWorkerToDrain(t *testing.T) {
	u, _ := SystemdUnit("/bin/x", nil, 0)
	if !strings.Contains(u, "\nTimeoutStopSec=90\n") {
		t.Errorf("systemd unit needs TimeoutStopSec=90:\n%s", u)
	}
	p, err := LaunchdPlist("/bin/x", nil, "/tmp/l")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(p, "<key>ExitTimeOut</key>\n\t<integer>90</integer>") {
		t.Errorf("LaunchAgent needs ExitTimeOut 90:\n%s", p)
	}
}
