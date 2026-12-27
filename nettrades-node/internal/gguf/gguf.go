// =============================================================================
// FILE: nettrades-node/internal/gguf/gguf.go
// PURPOSE:
//   Reads the metadata at the start of a GGUF model file: the model's
//   architecture, its context length and whether its chat template handles
//   tools (#184: GET /v1/models shows these so editors can choose which
//   models agent mode may use), and the attention shape the KV cache size
//   is estimated from (the memory check before a model loads, #102).
//
//   Only the header and the key/value metadata are read, never the tensor
//   data. Every length in the file is checked against a limit before
//   anything is allocated, so a damaged or hostile file gives an error, not
//   a huge allocation.
//
//   Format (little endian): "GGUF", version uint32 (2 or 3), tensor count
//   uint64, metadata count uint64, then each entry: key (uint64 length +
//   bytes), value type uint32, value.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package gguf

import (
	"bufio"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"os"
	"regexp"
	"strings"
)

// ErrFormat: the file isn't a GGUF file this reader understands.
var ErrFormat = errors.New("gguf: not a readable GGUF file")

// Value types.
const (
	tUint8   = 0
	tInt8    = 1
	tUint16  = 2
	tInt16   = 3
	tUint32  = 4
	tInt32   = 5
	tFloat32 = 6
	tBool    = 7
	tString  = 8
	tArray   = 9
	tUint64  = 10
	tInt64   = 11
	tFloat64 = 12
)

// Limits on what a file may claim.
const (
	maxKeyLen     = 1 << 16  // a metadata key
	maxStringLen  = 16 << 20 // a string value (chat templates are tens of KB)
	maxEntries    = 1 << 20  // metadata entries
	maxArrayItems = 1 << 24  // elements of one array (token lists are ~150k)
)

// Info is what the NODE uses from a model's metadata.
type Info struct {
	Architecture  string
	ContextLength uint64
	// ToolCalls: the chat template takes a list of tools, so the engine can
	// offer tool calling with this model.
	ToolCalls bool
	// Thinking: the model can think before it answers, and a caller can
	// switch that (enable_thinking). "on" or "off" is what its maker chose
	// for a caller that doesn't say; "" is a model without the switch.
	Thinking string
	// The attention shape, from "<architecture>.*" keys (0: not in the
	// file): layers, model width, attention heads, key/value heads, and
	// the per-head key and value sizes when the model states them.
	BlockCount      uint64
	EmbeddingLength uint64
	HeadCount       uint64
	HeadCountKV     uint64
	KeyLength       uint64
	ValueLength     uint64
}

// KVBytes estimates the KV cache for ctx tokens (ctx 0: the model's own
// context) at llama.cpp's default cache type, f16 (2 bytes a value): for
// each layer, a key and a value of the head size for each key/value head
// and token. 0 when the shape isn't in the file. Models whose head counts
// differ per layer (arrays in the file) are reported as unknown.
func (i Info) KVBytes(ctx uint64) uint64 {
	if ctx == 0 {
		ctx = i.ContextLength
	}
	kvHeads := i.HeadCountKV
	if kvHeads == 0 {
		kvHeads = i.HeadCount // no grouped-query attention
	}
	keyLen, valLen := i.KeyLength, i.ValueLength
	if (keyLen == 0 || valLen == 0) && i.HeadCount > 0 {
		head := i.EmbeddingLength / i.HeadCount
		if keyLen == 0 {
			keyLen = head
		}
		if valLen == 0 {
			valLen = head
		}
	}
	if ctx == 0 || i.BlockCount == 0 || kvHeads == 0 || keyLen == 0 || valLen == 0 {
		return 0
	}
	return i.BlockCount * ctx * kvHeads * (keyLen + valLen) * 2
}

// archKeys are the "<architecture>.<suffix>" keys read, by suffix.
var archKeys = []string{
	".context_length",
	".block_count",
	".embedding_length",
	".attention.head_count",
	".attention.head_count_kv",
	".attention.key_length",
	".attention.value_length",
}

func archKey(key string) (arch, suffix string, ok bool) {
	for _, s := range archKeys {
		if strings.HasSuffix(key, s) && len(key) > len(s) {
			return strings.TrimSuffix(key, s), s, true
		}
	}
	return "", "", false
}

// ReadFile reads the metadata of the GGUF file at path.
func ReadFile(path string) (Info, error) {
	f, err := os.Open(path)
	if err != nil {
		return Info{}, err
	}
	defer f.Close()
	return Read(f)
}

type reader struct {
	r *bufio.Reader
}

func (r *reader) u32() (uint32, error) {
	var b [4]byte
	if _, err := io.ReadFull(r.r, b[:]); err != nil {
		return 0, err
	}
	return binary.LittleEndian.Uint32(b[:]), nil
}

func (r *reader) u64() (uint64, error) {
	var b [8]byte
	if _, err := io.ReadFull(r.r, b[:]); err != nil {
		return 0, err
	}
	return binary.LittleEndian.Uint64(b[:]), nil
}

func (r *reader) skip(n uint64) error {
	_, err := r.r.Discard(int(n))
	return err
}

// str reads a string up to max bytes; keep false discards it.
func (r *reader) str(max uint64, keep bool) (string, error) {
	n, err := r.u64()
	if err != nil {
		return "", err
	}
	if n > max {
		return "", fmt.Errorf("%w: a string is too long (%d bytes)", ErrFormat, n)
	}
	if !keep {
		return "", r.skip(n)
	}
	b := make([]byte, n)
	if _, err := io.ReadFull(r.r, b); err != nil {
		return "", err
	}
	return string(b), nil
}

// fixedSize is the size of a fixed-size value type, or 0.
func fixedSize(t uint32) uint64 {
	switch t {
	case tUint8, tInt8, tBool:
		return 1
	case tUint16, tInt16:
		return 2
	case tUint32, tInt32, tFloat32:
		return 4
	case tUint64, tInt64, tFloat64:
		return 8
	}
	return 0
}

// uint reads an unsigned or signed integer value as uint64 (negative: 0).
func (r *reader) uint(t uint32) (uint64, bool, error) {
	switch t {
	case tUint32:
		v, err := r.u32()
		return uint64(v), true, err
	case tInt32:
		v, err := r.u32()
		if int32(v) < 0 {
			return 0, true, err
		}
		return uint64(v), true, err
	case tUint64:
		v, err := r.u64()
		return v, true, err
	case tInt64:
		v, err := r.u64()
		if int64(v) < 0 {
			return 0, true, err
		}
		return v, true, err
	}
	return 0, false, nil
}

// skipValue discards a value of type t.
func (r *reader) skipValue(t uint32, depth int) error {
	if n := fixedSize(t); n > 0 {
		return r.skip(n)
	}
	switch t {
	case tString:
		_, err := r.str(maxStringLen, false)
		return err
	case tArray:
		if depth > 2 {
			return fmt.Errorf("%w: arrays nested too deeply", ErrFormat)
		}
		et, err := r.u32()
		if err != nil {
			return err
		}
		n, err := r.u64()
		if err != nil {
			return err
		}
		if n > maxArrayItems {
			return fmt.Errorf("%w: an array is too long (%d items)", ErrFormat, n)
		}
		if sz := fixedSize(et); sz > 0 {
			return r.skip(n * sz)
		}
		for i := uint64(0); i < n; i++ {
			if err := r.skipValue(et, depth+1); err != nil {
				return err
			}
		}
		return nil
	}
	return fmt.Errorf("%w: unknown value type %d", ErrFormat, t)
}

// Read reads the metadata from r.
func Read(src io.Reader) (Info, error) {
	r := &reader{r: bufio.NewReaderSize(src, 1<<16)}
	var magic [4]byte
	if _, err := io.ReadFull(r.r, magic[:]); err != nil || string(magic[:]) != "GGUF" {
		return Info{}, ErrFormat
	}
	ver, err := r.u32()
	if err != nil || (ver != 2 && ver != 3) {
		return Info{}, fmt.Errorf("%w: version %d", ErrFormat, ver)
	}
	if _, err := r.u64(); err != nil { // tensor count
		return Info{}, ErrFormat
	}
	n, err := r.u64()
	if err != nil || n > maxEntries {
		return Info{}, fmt.Errorf("%w: %d metadata entries", ErrFormat, n)
	}
	var info Info
	var template string
	// Values by architecture, then suffix: the architecture key may come
	// after them.
	byArch := map[string]map[string]uint64{}
	for i := uint64(0); i < n; i++ {
		key, err := r.str(maxKeyLen, true)
		if err != nil {
			return Info{}, wrap(err)
		}
		t, err := r.u32()
		if err != nil {
			return Info{}, wrap(err)
		}
		switch {
		case key == "general.architecture" && t == tString:
			if info.Architecture, err = r.str(256, true); err != nil {
				return Info{}, wrap(err)
			}
		case key == "tokenizer.chat_template" && t == tString:
			if template, err = r.str(maxStringLen, true); err != nil {
				return Info{}, wrap(err)
			}
		case isArchKey(key):
			v, ok, err := r.uint(t)
			if err != nil {
				return Info{}, wrap(err)
			}
			if !ok {
				if err := r.skipValue(t, 0); err != nil {
					return Info{}, wrap(err)
				}
				continue
			}
			arch, suffix, _ := archKey(key)
			if byArch[arch] == nil {
				byArch[arch] = map[string]uint64{}
			}
			byArch[arch][suffix] = v
		default:
			if err := r.skipValue(t, 0); err != nil {
				return Info{}, wrap(err)
			}
		}
	}
	a := byArch[info.Architecture]
	info.ContextLength = a[".context_length"]
	info.BlockCount = a[".block_count"]
	info.EmbeddingLength = a[".embedding_length"]
	info.HeadCount = a[".attention.head_count"]
	info.HeadCountKV = a[".attention.head_count_kv"]
	info.KeyLength = a[".attention.key_length"]
	info.ValueLength = a[".attention.value_length"]
	info.ToolCalls = templateTakesTools(template)
	info.Thinking = templateThinks(template)
	return info, nil
}

func isArchKey(key string) bool { _, _, ok := archKey(key); return ok }

// templateTakesTools: the Jinja chat template uses the "tools" variable,
// which is how templates for tool-calling models receive the tool list.
func templateTakesTools(t string) bool {
	return strings.Contains(t, "tools")
}

// Ways in which a template says that a model thinks only when it is asked to.
var thinksWhenAsked = regexp.MustCompile(`enable_thinking\s+is\s+true|enable_thinking\s*\|\s*default\(\s*[fF]alse`)

// templateThinks reads the maker's own choice from the chat template. The
// engine switches thinking on for every template that has the switch, also
// where the maker left it off because a small model thinks in circles.
func templateThinks(t string) string {
	switch {
	case !strings.Contains(t, "enable_thinking"):
		return ""
	case thinksWhenAsked.MatchString(t):
		return "off"
	}
	return "on"
}

func wrap(err error) error {
	if errors.Is(err, ErrFormat) {
		return err
	}
	if errors.Is(err, io.EOF) || errors.Is(err, io.ErrUnexpectedEOF) {
		return fmt.Errorf("%w: the file ends early", ErrFormat)
	}
	return err
}
