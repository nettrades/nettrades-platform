package mcp

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"testing"
	"time"
)

// TestMain is the server too: the tests start this program again, with the
// kind of server that it has to be.
func TestMain(m *testing.M) {
	if kind := os.Getenv("NT_MCP_SERVER"); kind != "" {
		serve(kind)
		return
	}
	os.Exit(m.Run())
}

func reply(id json.RawMessage, result string) {
	fmt.Printf(`{"jsonrpc":"2.0","id":%s,"result":%s}`+"\n", id, result)
}

func refuse(id json.RawMessage, code int) {
	fmt.Printf(`{"jsonrpc":"2.0","id":%s,"error":{"code":%d,"message":"no such method"}}`+"\n", id, code)
}

const oneTool = `{"name":"echo","description":"Says it again","inputSchema":{"type":"object"},"annotations":{"readOnlyHint":true,"openWorldHint":false}}`

// serve is a server of a kind: new, old, silent (to what it doesn't know),
// slow, another version, or one with a fault.
func serve(kind string) {
	fmt.Fprintln(os.Stderr, "a word to the person")
	fmt.Println("Welcome! This line isn't a message.")
	if kind == "stays" {
		if child := exec.Command(os.Args[0]); os.Getenv("NT_MCP_CHILD") == "" {
			child.Env = append(os.Environ(), "NT_MCP_CHILD=1")
			child.Stdout = os.Stdout
			_ = child.Start()
			fmt.Fprintf(os.Stderr, "child=%d.", child.Process.Pid)
		} else {
			time.Sleep(time.Minute)
		}
	}
	greeted, modern := false, kind != "old" && kind != "silent" && kind != "unknown-version"
	in := bufio.NewScanner(os.Stdin)
	for in.Scan() {
		var m struct {
			ID     json.RawMessage
			Method string
			Params struct {
				Meta      map[string]any `json:"_meta"`
				Version   string         `json:"protocolVersion"`
				Cursor    *string
				Name      string
				Arguments map[string]string
			}
		}
		if json.Unmarshal(in.Bytes(), &m) != nil {
			os.Exit(3)
		}
		if modern && m.ID != nil && m.Params.Meta["io.modelcontextprotocol/protocolVersion"] != Version {
			refuse(m.ID, -32602)
			continue
		}
		switch m.Method {
		case "server/discover":
			switch kind {
			case "old", "unknown-version":
				refuse(m.ID, -32601)
			case "silent":
			case "hangs":
				time.Sleep(time.Minute)
			case "stops":
				os.Exit(1)
			case "other":
				fmt.Printf(`{"jsonrpc":"2.0","id":%s,"error":{"code":-32022,"message":"Unsupported","data":{"supported":["2030-01-01"]}}}`+"\n", m.ID)
			default:
				if kind == "slow" {
					time.Sleep(400 * time.Millisecond)
				}
				reply(m.ID, `{"resultType":"complete","supportedVersions":["2026-07-28"],"capabilities":{"tools":{}}}`)
			}
		case "initialize":
			version := m.Params.Version
			if kind == "unknown-version" {
				version = "1999-01-01"
			}
			if kind == "silent" {
				version = "2024-11-05"
			}
			reply(m.ID, `{"protocolVersion":"`+version+`","capabilities":{"tools":{}},"serverInfo":{"name":"x","version":"1"}}`)
		case "notifications/initialized":
			greeted = true
			fmt.Println(`{"jsonrpc":"2.0","id":"r1","method":"roots/list"}`)
		case "":
			fmt.Fprintf(os.Stderr, "it got an answer: %s.", in.Text())
		case "notifications/cancelled":
			fmt.Fprint(os.Stderr, "cancelled.")
		case "tools/list":
			switch {
			case !modern && !greeted:
				refuse(m.ID, -32002)
			case kind == "endless":
				reply(m.ID, `{"tools":[],"nextCursor":""}`)
			case kind == "twice":
				reply(m.ID, `{"tools":[`+oneTool+`,`+oneTool+`]}`)
			case kind == "badly":
				reply(m.ID, `{"tools":[{"name":"x","inputSchema":null}]}`)
			case kind == "flood":
				fmt.Println(`{"a":"` + strings.Repeat("x", maxLine+10) + `"}`)
			case m.Params.Cursor == nil:
				reply(m.ID, `{"resultType":"complete","tools":[`+oneTool+`],"nextCursor":""}`)
			default:
				reply(m.ID, `{"resultType":"complete","tools":[{"name":"second","inputSchema":{"type":"object"}}]}`)
			}
		case "tools/call":
			switch m.Params.Name {
			case "echo":
				text, _ := json.Marshal(m.Params.Arguments["text"])
				reply(m.ID, `{"content":[{"type":"text","text":`+string(text)+`},{"type":"image","data":"AA==","mimeType":"image/png"},{"type":"resource","resource":{"uri":"a:b","text":"inside"}}]}`)
			case "structured":
				reply(m.ID, `{"resultType":"complete","content":[],"structuredContent":{"a":1}}`)
			case "fails":
				reply(m.ID, `{"resultType":"complete","content":[{"type":"text","text":"not today"}],"isError":true}`)
			case "asks":
				reply(m.ID, `{"resultType":"input_required","inputRequests":{"x":{}}}`)
			case "env":
				text, _ := json.Marshal(strings.Join(os.Environ(), "|"))
				reply(m.ID, `{"content":[{"type":"text","text":`+string(text)+`}]}`)
			case "crash":
				os.Exit(1)
			case "never":
			default:
				refuse(m.ID, -32602)
			}
		}
	}
	if kind == "stays" {
		time.Sleep(time.Minute)
	}
}

var quick = Times{Probe: 150 * time.Millisecond, Start: 5 * time.Second, End: 300 * time.Millisecond}

func started(t *testing.T, kind string, times Times) (*Client, error) {
	t.Helper()
	env := []string{"NT_MCP_SERVER=" + kind}
	if root := os.Getenv("SYSTEMROOT"); root != "" {
		env = append(env, "SYSTEMROOT="+root)
	}
	c, err := Start(t.Context(), Command{Path: os.Args[0], Env: env, Name: "NETTRADES", NodeVersion: "1"}, times)
	if err == nil {
		t.Cleanup(c.Close)
	}
	return c, err
}

func TestServersOfEveryVersion(t *testing.T) {
	for kind, version := range map[string]string{"new": Version, "slow": Version, "old": "2025-11-25", "silent": "2024-11-05"} {
		t.Run(kind, func(t *testing.T) {
			t.Parallel()
			c, err := started(t, kind, quick)
			if err != nil {
				t.Fatal(err)
			}
			if c.Speaks() != version {
				t.Errorf("it speaks %s", c.Speaks())
			}
			tools, err := c.Tools(t.Context())
			if err != nil || len(tools) != 2 || tools[0].Name != "echo" || !tools[0].Annotations.ReadOnly || tools[0].Annotations.OpenWorld == nil || tools[1].Name != "second" || tools[1].Annotations.OpenWorld != nil {
				t.Fatalf("%+v %v", tools, err)
			}
			text, failed, err := c.Call(t.Context(), "echo", json.RawMessage(`{"text":"Zoë\n2"}`))
			if err != nil || failed || text != "Zoë\n2\n[image: only text can be read here]\ninside" {
				t.Errorf("%q %v %v", text, failed, err)
			}
			// What it says to the person comes on a way of its own, and can
			// arrive after its answers.
			for end := time.Now().Add(5 * time.Second); !strings.Contains(c.Said(), "a word to the person"); time.Sleep(10 * time.Millisecond) {
				if time.Now().After(end) {
					t.Fatalf("it said %q", c.Said())
				}
			}
		})
	}
}

func TestAnswersOfTools(t *testing.T) {
	c, err := started(t, "new", quick)
	if err != nil {
		t.Fatal(err)
	}
	if text, failed, err := c.Call(t.Context(), "structured", nil); err != nil || failed || text != `{"a":1}` {
		t.Errorf("%q %v %v", text, failed, err)
	}
	if text, failed, err := c.Call(t.Context(), "fails", nil); err != nil || !failed || text != "not today" {
		t.Errorf("%q %v %v", text, failed, err)
	}
	if _, _, err := c.Call(t.Context(), "asks", nil); err == nil || !strings.Contains(err.Error(), "wants to ask") {
		t.Error(err)
	}
	var no *Error
	if _, _, err := c.Call(t.Context(), "none", nil); !errors.As(err, &no) {
		t.Error(err)
	}
	// It gets the environment that it was given, and nothing of the NODE's.
	t.Setenv("NT_SECRET", "x")
	if text, _, err := c.Call(t.Context(), "env", nil); err != nil || strings.Contains(text, "NT_SECRET") || strings.Contains(text, "HOME=") {
		t.Errorf("%q %v", text, err)
	}
}

func TestServersThatDontWork(t *testing.T) {
	short := quick
	short.Start = 700 * time.Millisecond
	for kind, why := range map[string]string{"hangs": "didn't answer", "stops": "has stopped", "other": "doesn't know the version", "unknown-version": "isn't known here"} {
		t.Run(kind, func(t *testing.T) {
			t.Parallel()
			if _, err := started(t, kind, short); err == nil || !strings.Contains(err.Error(), why) {
				t.Error(err)
			}
		})
	}
	for _, kind := range []string{"endless", "twice", "badly", "flood"} {
		t.Run(kind, func(t *testing.T) {
			t.Parallel()
			c, err := started(t, kind, quick)
			if err != nil {
				t.Fatal(err)
			}
			if tools, err := c.Tools(t.Context()); err == nil {
				t.Error(tools)
			}
		})
	}
	if _, err := Start(t.Context(), Command{Path: "/there/is/none"}, quick); err == nil {
		t.Error("a program that isn't there")
	}
}

func TestACallThatIsGivenUp(t *testing.T) {
	c, err := started(t, "new", quick)
	if err != nil {
		t.Fatal(err)
	}
	ctx, done := context.WithTimeout(t.Context(), 100*time.Millisecond)
	defer done()
	if _, _, err := c.Call(ctx, "never", nil); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatal(err)
	}
	for end := time.Now().Add(5 * time.Second); !strings.Contains(c.Said(), "cancelled."); time.Sleep(10 * time.Millisecond) {
		if time.Now().After(end) {
			t.Fatal("the server never heard of it")
		}
	}
	// The others go on.
	if text, _, err := c.Call(t.Context(), "structured", nil); err != nil || text == "" {
		t.Error(text, err)
	}
	if _, _, err := c.Call(t.Context(), "crash", nil); !errors.Is(err, ErrGone) {
		t.Error(err)
	}
	<-c.Gone()
	if _, err := c.Tools(t.Context()); !errors.Is(err, ErrGone) {
		t.Error(err)
	}
}

// Nothing stays behind, also not what the server has started.
func TestStopping(t *testing.T) {
	c, err := started(t, "stays", quick)
	if err != nil {
		t.Fatal(err)
	}
	begun := time.Now()
	c.Close()
	c.Close()
	if took := time.Since(begun); took > 4*time.Second {
		t.Errorf("it took %s", took)
	}
	_, rest, _ := strings.Cut(c.Said(), "child=")
	number, _, _ := strings.Cut(rest, ".")
	pid, err := strconv.Atoi(number)
	if err != nil {
		t.Fatalf("%q", c.Said())
	}
	for end := time.Now().Add(5 * time.Second); lives(pid); time.Sleep(20 * time.Millisecond) {
		if time.Now().After(end) {
			t.Fatal("what it started goes on")
		}
	}
}
