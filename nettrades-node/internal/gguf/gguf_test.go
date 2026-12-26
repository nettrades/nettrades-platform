package gguf

import (
	"bytes"
	"encoding/binary"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// builder writes a GGUF header with metadata, the way llama.cpp lays it out.
type builder struct {
	b  bytes.Buffer
	kv int
	kb bytes.Buffer
}

func (g *builder) str(w *bytes.Buffer, s string) {
	binary.Write(w, binary.LittleEndian, uint64(len(s)))
	w.WriteString(s)
}

func (g *builder) key(k string, typ uint32) {
	g.kv++
	g.str(&g.kb, k)
	binary.Write(&g.kb, binary.LittleEndian, typ)
}

func (g *builder) String(k, v string) *builder { g.key(k, tString); g.str(&g.kb, v); return g }
func (g *builder) U32(k string, v uint32) *builder {
	g.key(k, tUint32)
	binary.Write(&g.kb, binary.LittleEndian, v)
	return g
}
func (g *builder) U64(k string, v uint64) *builder {
	g.key(k, tUint64)
	binary.Write(&g.kb, binary.LittleEndian, v)
	return g
}
func (g *builder) F32(k string, v float32) *builder {
	g.key(k, tFloat32)
	binary.Write(&g.kb, binary.LittleEndian, v)
	return g
}
func (g *builder) Bool(k string, v bool) *builder {
	g.key(k, tBool)
	b := byte(0)
	if v {
		b = 1
	}
	g.kb.WriteByte(b)
	return g
}
func (g *builder) Strings(k string, vs ...string) *builder {
	g.key(k, tArray)
	binary.Write(&g.kb, binary.LittleEndian, uint32(tString))
	binary.Write(&g.kb, binary.LittleEndian, uint64(len(vs)))
	for _, v := range vs {
		g.str(&g.kb, v)
	}
	return g
}
func (g *builder) I32s(k string, vs ...int32) *builder {
	g.key(k, tArray)
	binary.Write(&g.kb, binary.LittleEndian, uint32(tInt32))
	binary.Write(&g.kb, binary.LittleEndian, uint64(len(vs)))
	for _, v := range vs {
		binary.Write(&g.kb, binary.LittleEndian, v)
	}
	return g
}

func (g *builder) Bytes() []byte {
	var out bytes.Buffer
	out.WriteString("GGUF")
	binary.Write(&out, binary.LittleEndian, uint32(3))
	binary.Write(&out, binary.LittleEndian, uint64(0)) // tensors
	binary.Write(&out, binary.LittleEndian, uint64(g.kv))
	out.Write(g.kb.Bytes())
	out.WriteString("tensor data follows")
	return out.Bytes()
}

func write(t *testing.T, b []byte) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "m.gguf")
	if err := os.WriteFile(p, b, 0o644); err != nil {
		t.Fatal(err)
	}
	return p
}

const toolTemplate = `{%- if tools %}{{- '<tools>' }}{%- for tool in tools %}{{ tool | tojson }}{%- endfor %}{%- endif %}`

func TestReadsContextLengthAndToolSupport(t *testing.T) {
	b := (&builder{}).
		String("general.architecture", "qwen2").
		U32("qwen2.block_count", 28).
		F32("qwen2.rope.freq_base", 1e6).
		Bool("general.something", true).
		Strings("tokenizer.ggml.tokens", "a", "b", "c").
		I32s("tokenizer.ggml.token_type", 1, 1, 1).
		U32("qwen2.context_length", 131072).
		String("tokenizer.chat_template", toolTemplate).
		Bytes()
	info, err := ReadFile(write(t, b))
	if err != nil {
		t.Fatal(err)
	}
	if info.Architecture != "qwen2" || info.ContextLength != 131072 || !info.ToolCalls {
		t.Fatalf("info = %+v", info)
	}
}

func TestUint64ContextAndNoTools(t *testing.T) {
	b := (&builder{}).
		String("general.architecture", "llama").
		U64("llama.context_length", 8192).
		String("tokenizer.chat_template", "{% for m in messages %}{{ m.content }}{% endfor %}").
		Bytes()
	info, err := ReadFile(write(t, b))
	if err != nil {
		t.Fatal(err)
	}
	if info.ContextLength != 8192 || info.ToolCalls {
		t.Fatalf("info = %+v", info)
	}
}

func TestThinkingIsWhatTheMakerChose(t *testing.T) {
	for template, want := range map[string]string{
		"{{ messages }}": "",
		// Qwen3.5 0.8B and 2B, and Gemma 4.
		"{%- if enable_thinking is defined and enable_thinking is true %}<think>{% endif %}": "off",
		"{%- set enable_thinking = enable_thinking | default(false) -%}":                     "off",
		// Qwen3.5 4B and 9B.
		"{%- if enable_thinking is defined and enable_thinking is false %}</think>{% endif %}": "on",
		"{%- set enable_thinking = enable_thinking | default(true) -%}":                        "on",
	} {
		b := (&builder{}).String("general.architecture", "x").String("tokenizer.chat_template", template).Bytes()
		if info, err := ReadFile(write(t, b)); err != nil || info.Thinking != want {
			t.Errorf("%q: %q %v, want %q", template, info.Thinking, err, want)
		}
	}
}

func TestNotAGGUFFile(t *testing.T) {
	for name, b := range map[string][]byte{
		"empty":     nil,
		"text":      []byte("hello world, not a model"),
		"truncated": (&builder{}).String("general.architecture", "llama").Bytes()[:30],
	} {
		if _, err := ReadFile(write(t, b)); err == nil {
			t.Errorf("%s: no error", name)
		}
	}
}

func TestHugeLengthsAreRefusedNotAllocated(t *testing.T) {
	var kb bytes.Buffer
	binary.Write(&kb, binary.LittleEndian, uint64(1<<40)) // key length
	var out bytes.Buffer
	out.WriteString("GGUF")
	binary.Write(&out, binary.LittleEndian, uint32(3))
	binary.Write(&out, binary.LittleEndian, uint64(0))
	binary.Write(&out, binary.LittleEndian, uint64(1))
	out.Write(kb.Bytes())
	_, err := ReadFile(write(t, out.Bytes()))
	if !errors.Is(err, ErrFormat) {
		t.Fatalf("err = %v", err)
	}
	if !strings.Contains(err.Error(), "too long") {
		t.Fatalf("err = %v", err)
	}
}

func TestUnknownValueTypeIsAnError(t *testing.T) {
	g := &builder{}
	g.key("x", 99)
	if _, err := ReadFile(write(t, g.Bytes())); !errors.Is(err, ErrFormat) {
		t.Fatalf("err = %v", err)
	}
}

func TestKVCacheEstimateFromTheAttentionShape(t *testing.T) {
	// Llama 3 8B: 32 layers, 4096 wide, 32 heads, 8 KV heads (head size
	// 128). An f16 KV cache at 4096 tokens: 2 × 32 × 4096 × 8 × 128 × 2
	// bytes = 512 MiB.
	b := (&builder{}).
		String("general.architecture", "llama").
		U32("llama.block_count", 32).
		U32("llama.embedding_length", 4096).
		U32("llama.attention.head_count", 32).
		U32("llama.attention.head_count_kv", 8).
		U32("llama.context_length", 8192).
		U32("other.block_count", 99). // another architecture's key: ignored
		Bytes()
	info, err := ReadFile(write(t, b))
	if err != nil {
		t.Fatal(err)
	}
	if got := info.KVBytes(4096); got != 512<<20 {
		t.Fatalf("KVBytes(4096) = %d, want 512 MiB; info = %+v", got, info)
	}
	if got := info.KVBytes(0); got != 1<<30 {
		t.Fatalf("KVBytes(0) is at the model's own context (8192): %d", got)
	}
}

func TestKVCacheUsesExplicitKeyAndValueLengths(t *testing.T) {
	b := (&builder{}).
		String("general.architecture", "gemma").
		U32("gemma.block_count", 10).
		U32("gemma.embedding_length", 2048).
		U32("gemma.attention.head_count", 8).
		U32("gemma.attention.key_length", 256).
		U32("gemma.attention.value_length", 128).
		Bytes()
	info, err := ReadFile(write(t, b))
	if err != nil {
		t.Fatal(err)
	}
	// No head_count_kv: every head has its own K and V. 10 × 1000 × 8 ×
	// (256 + 128) × 2 bytes.
	if got, want := info.KVBytes(1000), uint64(10*1000*8*(256+128)*2); got != want {
		t.Fatalf("KVBytes = %d, want %d", got, want)
	}
}

func TestKVCacheUnknownWithoutTheShape(t *testing.T) {
	b := (&builder{}).String("general.architecture", "llama").U32("llama.block_count", 32).Bytes()
	info, err := ReadFile(write(t, b))
	if err != nil {
		t.Fatal(err)
	}
	if got := info.KVBytes(4096); got != 0 {
		t.Fatalf("an unknown shape gives 0 (unknown), got %d", got)
	}
}
