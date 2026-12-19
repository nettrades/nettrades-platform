package worker

import (
	"reflect"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

func TestPlanOneRPCServerPerGPUPinnedToIt(t *testing.T) {
	procs, err := Plan(Config{Bin: "/opt/nettrades/rpc-server", Host: "10.8.0.5", BasePort: 50052, GPUs: []gpu.Info{
		{Vendor: "nvidia", Index: 0, Name: "A"}, {Vendor: "nvidia", Index: 1, Name: "B"}, {Vendor: "amd", Index: 0, Name: "C"},
	}})
	if err != nil {
		t.Fatal(err)
	}
	want := []Proc{
		{Args: []string{"-H", "10.8.0.5", "-p", "50052"}, Env: []string{"CUDA_VISIBLE_DEVICES=0"}, Port: 50052, Device: "nvidia:0 A"},
		{Args: []string{"-H", "10.8.0.5", "-p", "50053"}, Env: []string{"CUDA_VISIBLE_DEVICES=1"}, Port: 50053, Device: "nvidia:1 B"},
		{Args: []string{"-H", "10.8.0.5", "-p", "50054"}, Env: []string{"HIP_VISIBLE_DEVICES=0"}, Port: 50054, Device: "amd:0 C"},
	}
	if !reflect.DeepEqual(procs, want) {
		t.Fatalf("plan:\n got %+v\nwant %+v", procs, want)
	}
	for _, p := range procs {
		for _, a := range p.Args {
			if strings.HasPrefix(a, "--mem") || a == "-m" {
				t.Fatal("rpc-server must not get a memory flag: its meaning differs between builds")
			}
		}
	}
}

func TestPlanWithoutGPUsRunsOneCPUServer(t *testing.T) {
	procs, err := Plan(Config{Bin: "rpc-server", Host: "192.168.1.20", BasePort: 50052})
	if err != nil || len(procs) != 1 || procs[0].Device != "cpu" || len(procs[0].Env) != 0 {
		t.Fatalf("plan = %+v, %v", procs, err)
	}
}

func TestPlanRefusesWildcardAndOtherBadAddresses(t *testing.T) {
	for _, host := range []string{"", "0.0.0.0", "::", "[::]", "224.0.0.1", "rig.example.com", "10.8.0.5:50052"} {
		if _, err := Plan(Config{Bin: "rpc-server", Host: host, BasePort: 50052}); err == nil {
			t.Errorf("host %q must be refused", host)
		}
	}
}

func TestPlanRefusesBadPorts(t *testing.T) {
	gpus := []gpu.Info{{Vendor: "nvidia", Index: 0}, {Vendor: "nvidia", Index: 1}}
	for _, port := range []int{0, 80, 1023, 65535, 70000} {
		if _, err := Plan(Config{Bin: "rpc-server", Host: "10.8.0.5", BasePort: port, GPUs: gpus}); err == nil {
			t.Errorf("base port %d must be refused (two GPUs need two ports)", port)
		}
	}
}

func TestBackends(t *testing.T) {
	procs := []Proc{{Port: 50052}, {Port: 50053}}
	if got := Backends("10.8.0.5", procs); !reflect.DeepEqual(got, []string{"10.8.0.5:50052", "10.8.0.5:50053"}) {
		t.Fatalf("v4: %v", got)
	}
	if got := Backends("fd00::5", procs[:1]); !reflect.DeepEqual(got, []string{"[fd00::5]:50052"}) {
		t.Fatalf("v6: %v", got)
	}
}

func TestReportedVRAMKeepsTheReserveBack(t *testing.T) {
	gpus := []gpu.Info{
		{Vendor: "nvidia", VRAMTotalMiB: 24576, Display: gpu.DisplayOff},
		{Vendor: "nvidia", VRAMTotalMiB: 8192, Display: gpu.DisplayOn},
		{Vendor: "nvidia", VRAMTotalMiB: 256, Display: gpu.DisplayOn},
	}
	got := ReportedVRAM(gpus)
	if len(got) != 3 || got[0] >= 24576 || got[1] >= got[0] || got[2] != 0 {
		t.Fatalf("reported VRAM = %v (each GPU keeps its reserve back; never below zero)", got)
	}
}

// Halt stops rpc-server for good and withdraws the addresses from the
// heartbeat, so the Coordinator sends no more work (#233).
func TestHaltWithdrawsTheBackends(t *testing.T) {
	w := &Workers{Host: "10.44.0.7", Procs: []Proc{{Port: 50052, Device: "cpu"}}}
	if len(w.Backends()) != 1 || w.Halted() != "" {
		t.Fatalf("before: %v %q", w.Backends(), w.Halted())
	}
	w.Halt("the firewall rule is gone")
	if b := w.Backends(); len(b) != 0 {
		t.Fatalf("a halted worker still offers %v", b)
	}
	if w.Halted() != "the firewall rule is gone" {
		t.Fatalf("reason %q", w.Halted())
	}
	w.Halt("again") // the first reason stays
	if w.Halted() != "the firewall rule is gone" {
		t.Fatalf("reason replaced: %q", w.Halted())
	}
}
