package selling

import (
	"reflect"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

// sellable returns the facts of a Linux computer without GPUs that passes
// every rule. Each test changes one thing and checks the answer.
func sellable() Facts {
	return Facts{
		OS:        "linux",
		GPUs:      gpu.Result{GPUs: []gpu.Info{}},
		Runsc:     Runsc{Path: "/usr/local/bin/runsc"},
		TPM:       TPM{Version2: true, MeasuredBootLog: true},
		Dedicated: true,
	}
}

func h100(driver string) gpu.Info {
	return gpu.Info{Vendor: "nvidia", Name: "NVIDIA H100 80GB HBM3", Driver: driver}
}

// testedH100 is a tested list with one family and one driver version.
var testedH100 = []TestedGPU{{Family: "H100", Tokens: []string{"H100"}, Drivers: []string{"570.172.08"}}}

func codes(d Decision) []string {
	out := []string{}
	for _, r := range d.Reasons {
		out = append(out, r.Code)
	}
	return out
}

func wantCodes(t *testing.T, d Decision, want ...string) {
	t.Helper()
	if want == nil {
		want = []string{} // no reasons expected; codes() never returns nil
	}
	if got := codes(d); !reflect.DeepEqual(got, want) {
		t.Fatalf("reasons: got %v, want %v (%+v)", got, want, d.Reasons)
	}
	if d.CanSell != (len(want) == 0) {
		t.Fatalf("CanSell = %v with reasons %v", d.CanSell, want)
	}
}

func TestLinuxWithoutGPUsCanBeSold(t *testing.T) {
	wantCodes(t, Decide(sellable(), nil))
}

func TestWindowsAndMacOSAreNeverSold(t *testing.T) {
	for goos, name := range map[string]string{"windows": "Windows", "darwin": "macOS"} {
		f := sellable()
		f.OS = goos
		f.GPUs.GPUs = []gpu.Info{h100("570.172.08")}
		f.Runsc.SupportedDrivers = []string{"570.172.08"}
		d := Decide(f, testedH100)
		wantCodes(t, d, ReasonNotLinux)
		if !strings.Contains(d.Reasons[0].Message, name) {
			t.Errorf("%s: the message should name the OS: %q", goos, d.Reasons[0].Message)
		}
	}
}

func TestOtherGPUVendorsAreNeverSold(t *testing.T) {
	for _, vendor := range []string{"amd", "intel", "apple"} {
		f := sellable()
		f.GPUs.GPUs = []gpu.Info{{Vendor: vendor, Name: "Some GPU"}}
		wantCodes(t, Decide(f, testedH100), ReasonGPUNotNVIDIA)
	}
}

func TestEmptyTestedListSellsNoComputerWithAGPU(t *testing.T) {
	f := sellable()
	f.GPUs.GPUs = []gpu.Info{h100("570.172.08")}
	f.Runsc.SupportedDrivers = []string{"570.172.08"}
	wantCodes(t, Decide(f, nil), ReasonGPUNotTested)
}

func TestTestedNVIDIAGPUCanBeSold(t *testing.T) {
	f := sellable()
	f.GPUs.GPUs = []gpu.Info{h100("570.172.08"), h100("570.172.08")}
	f.Runsc.SupportedDrivers = []string{"550.54.15", "570.172.08"}
	wantCodes(t, Decide(f, testedH100))
}

func TestDriverNotTestedWithTheFamily(t *testing.T) {
	f := sellable()
	f.GPUs.GPUs = []gpu.Info{h100("575.64.03")}
	f.Runsc.SupportedDrivers = []string{"575.64.03"}
	wantCodes(t, Decide(f, testedH100), ReasonDriverNotTested)
}

func TestDriverNotListedByRunsc(t *testing.T) {
	f := sellable()
	f.GPUs.GPUs = []gpu.Info{h100("570.172.08")}
	f.Runsc.SupportedDrivers = []string{"550.54.15", "575.64.03"}
	wantCodes(t, Decide(f, testedH100), ReasonDriverNotInRunsc)
}

func TestDriverVersionsCompareAsNumbers(t *testing.T) {
	// runsc pads each field to two digits; nvidia-smi may not.
	f := sellable()
	f.GPUs.GPUs = []gpu.Info{h100("570.172.8")}
	f.Runsc.SupportedDrivers = []string{"570.172.08"}
	wantCodes(t, Decide(f, testedH100))
}

func TestUnreadableDriverVersionIsNotSold(t *testing.T) {
	for _, v := range []string{"", "[N/A]", "570", "570.x.08", "570.172.08.1", "-570.172.08"} {
		f := sellable()
		f.GPUs.GPUs = []gpu.Info{h100(v)}
		f.Runsc.SupportedDrivers = []string{"570.172.08"}
		wantCodes(t, Decide(f, testedH100), ReasonDriverUnknown)
	}
}

func TestRunscMissingOrUntrusted(t *testing.T) {
	f := sellable()
	f.Runsc = Runsc{}
	wantCodes(t, Decide(f, nil), ReasonRunscMissing)

	f = sellable()
	f.Runsc.Untrusted = "it isn't owned by root"
	d := Decide(f, nil)
	wantCodes(t, d, ReasonRunscUntrusted)
	if !strings.Contains(d.Reasons[0].Message, "it isn't owned by root") {
		t.Errorf("the message should say why: %q", d.Reasons[0].Message)
	}
}

func TestUnreadableRunscDriverListIsNotSold(t *testing.T) {
	f := sellable()
	f.GPUs.GPUs = []gpu.Info{h100("570.172.08")}
	f.Runsc.DriversErr = "exit status 1"
	wantCodes(t, Decide(f, testedH100), ReasonRunscDriversUnreadable)
}

func TestNotDedicatedIsNotSold(t *testing.T) {
	f := sellable()
	f.Dedicated = false
	wantCodes(t, Decide(f, nil), ReasonNotDedicated)
}

func TestMeasuredBootIsRequired(t *testing.T) {
	f := sellable()
	f.TPM = TPM{}
	wantCodes(t, Decide(f, nil), ReasonNoTPM2)

	f = sellable()
	f.TPM = TPM{Version2: true}
	wantCodes(t, Decide(f, nil), ReasonNoMeasuredBoot)
}

func TestFailedGPUDetectionIsNotSold(t *testing.T) {
	f := sellable()
	f.GPUs.Errors = map[string]string{"nvidia": "timed out"}
	wantCodes(t, Decide(f, nil), ReasonGPUDetectionFailed)
}

func TestEveryFailedRuleIsReported(t *testing.T) {
	f := Facts{
		OS: "linux",
		GPUs: gpu.Result{GPUs: []gpu.Info{
			{Vendor: "amd", Name: "AMD Radeon"},
			h100("570.172.08"),
		}},
	}
	wantCodes(t, Decide(f, nil),
		ReasonGPUNotNVIDIA, ReasonGPUNotTested, ReasonRunscMissing, ReasonNotDedicated, ReasonNoTPM2)
}

func TestTheSameReasonIsReportedOnce(t *testing.T) {
	f := sellable()
	for i := 0; i < 8; i++ {
		f.GPUs.GPUs = append(f.GPUs.GPUs, h100("570.172.08"))
	}
	f.Runsc.SupportedDrivers = []string{"570.172.08"}
	wantCodes(t, Decide(f, nil), ReasonGPUNotTested)
}

func TestFamilyTokensMatchWholeWords(t *testing.T) {
	tested := []TestedGPU{
		{Family: "L4", Tokens: []string{"L4"}, Drivers: []string{"570.172.08"}},
		{Family: "RTX 4090", Tokens: []string{"RTX", "4090"}, Drivers: []string{"570.172.08"}},
	}
	cases := map[string]bool{
		"NVIDIA L4":               true,
		"NVIDIA L40S":             false,
		"NVIDIA L40":              false,
		"NVIDIA GeForce RTX 4090": true,
		"NVIDIA GeForce RTX 4080": false,
		"NVIDIA H100 80GB HBM3":   false,
	}
	for name, want := range cases {
		if _, got := familyOf(name, tested); got != want {
			t.Errorf("familyOf(%q) = %v, want %v", name, got, want)
		}
	}
}

func TestParseSupportedDrivers(t *testing.T) {
	got := parseSupportedDrivers([]byte("535.183.01\n550.54.15\r\n\n570.172.08\n"))
	want := []string{"535.183.01", "550.54.15", "570.172.08"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %v, want %v", got, want)
	}
	if got := parseSupportedDrivers([]byte("nvproxy is not linked into this binary\n")); len(got) != 0 {
		t.Fatalf("text that isn't a version must be ignored: %v", got)
	}
}

// The messages are shown to administrators and may be sent to the
// Coordinator, so they never carry file paths or raw command output, even
// when the facts do.
func TestMessagesHaveNoPathsOrRawErrors(t *testing.T) {
	facts := []Facts{
		{OS: "linux", GPUs: gpu.Result{Errors: map[string]string{"nvidia": "open /dev/nvidiactl: permission denied"}}, Runsc: Runsc{}},
		{OS: "linux", GPUs: gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", Name: "NVIDIA H100", Driver: "570.172.08"}}},
			Runsc: Runsc{Path: "/opt/odd/place/runsc", Untrusted: "it isn't owned by root"}},
		{OS: "linux", GPUs: gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", Name: "NVIDIA H100", Driver: "570.172.08"}}},
			Runsc: Runsc{Path: "/usr/bin/runsc", DriversErr: "exec: /usr/bin/runsc: secret detail"}},
	}
	for i, f := range facts {
		d := Decide(f, nil)
		if d.CanSell || len(d.Reasons) == 0 {
			t.Fatalf("case %d: want a refusal with reasons, got %+v", i, d)
		}
		for _, r := range d.Reasons {
			if strings.Contains(r.Message, "/") || strings.Contains(r.Message, "secret detail") ||
				strings.Contains(r.Message, "permission denied") {
				t.Errorf("case %d: %s message carries a path or raw error: %q", i, r.Code, r.Message)
			}
		}
	}
}

// CheckFailed is the answer when the check itself can't finish.
func TestCheckFailedIsARefusal(t *testing.T) {
	d := CheckFailed("The check took too long.")
	if d.CanSell || len(d.Reasons) != 1 || d.Reasons[0].Code != ReasonCheckFailed {
		t.Fatalf("want one check_failed reason and CanSell false, got %+v", d)
	}
}

// Supported tells the Launcher whether selling can ever be turned on for
// this computer. Technology limits (not Linux, a GPU gVisor can't sandbox)
// rule it out for good, so the Launcher greys selling out. Other reasons
// can be fixed, so the computer is supported but can't be sold yet.
func TestSupportedSeparatesTechnologyLimitsFromFixableReasons(t *testing.T) {
	nvidia := gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", Name: "NVIDIA H100", Driver: "570.172.08"}}}
	cases := []struct {
		name          string
		f             Facts
		wantSupported bool
		permanent     []string // codes that must be marked permanent
	}{
		{"windows", Facts{OS: "windows"}, false, []string{ReasonNotLinux}},
		{"macos", Facts{OS: "darwin"}, false, []string{ReasonNotLinux}},
		{"linux with an AMD GPU", Facts{OS: "linux", GPUs: gpu.Result{GPUs: []gpu.Info{{Vendor: "amd", Name: "Radeon"}}}}, false, []string{ReasonGPUNotNVIDIA}},
		{"linux with NVIDIA, not yet", Facts{OS: "linux", GPUs: nvidia}, true, nil},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			d := Decide(c.f, nil)
			if d.CanSell {
				t.Fatalf("must not be sellable: %+v", d)
			}
			if d.Supported != c.wantSupported {
				t.Fatalf("Supported = %v, want %v: %+v", d.Supported, c.wantSupported, d)
			}
			perm := map[string]bool{}
			for _, r := range d.Reasons {
				if r.Permanent {
					perm[r.Code] = true
				}
			}
			for _, code := range c.permanent {
				if !perm[code] {
					t.Errorf("%s must be marked permanent: %+v", code, d.Reasons)
				}
			}
			if c.wantSupported && len(perm) > 0 {
				t.Errorf("no reason may be permanent here: %+v", d.Reasons)
			}
		})
	}
}

// The zero Decision, and a check that couldn't finish, are "can't be sold"
// and "not supported": selling stays greyed out until a check succeeds.
func TestDefaultIsNotSellableAndGreyedOut(t *testing.T) {
	var zero Decision
	if zero.CanSell || zero.Supported {
		t.Fatalf("zero Decision must be CanSell false, Supported false: %+v", zero)
	}
	if d := CheckFailed("x"); d.CanSell || d.Supported {
		t.Fatalf("CheckFailed must be CanSell false, Supported false: %+v", d)
	}
}
