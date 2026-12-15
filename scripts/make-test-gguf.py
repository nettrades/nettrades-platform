#!/usr/bin/env python3
"""
FILE: scripts/make-test-gguf.py
PURPOSE: Writes a tiny, random-weight llama GGUF (~0.5 MB) with a byte-fallback
vocabulary, so llama-server can load it and generate tokens in tests. The
output is meaningless text; it proves the engine runs, nothing about quality.
USAGE: pip install gguf numpy; python3 scripts/make-test-gguf.py <out.gguf>
"""

import sys

import gguf
import numpy as np

out = sys.argv[1]
toks = [b"<unk>", b"<s>", b"</s>"] + [("<0x%02X>" % i).encode() for i in range(256)]
words = [b"\xe2\x96\x81" + bytes([c]) for c in range(97, 123)] + [
    bytes([c]) for c in range(97, 123)
]
toks += words
types = [2, 3, 3] + [6] * 256 + [1] * len(words)
n_vocab = len(toks)
n_embd = 64
n_ff = 128
n_head = 4
n_layer = 2
w = gguf.GGUFWriter(out, "llama")
w.add_name("tiny-byte")
w.add_context_length(256)
w.add_embedding_length(n_embd)
w.add_block_count(n_layer)
w.add_feed_forward_length(n_ff)
w.add_head_count(n_head)
w.add_head_count_kv(n_head)
w.add_layer_norm_rms_eps(1e-5)
w.add_rope_dimension_count(n_embd // n_head)
w.add_tokenizer_model("llama")
w.add_token_list(toks)
w.add_token_scores([0.0] * 3 + [-1000.0] * 256 + [-1.0] * len(words))
w.add_token_types(types)
w.add_bos_token_id(1)
w.add_eos_token_id(2)
w.add_unk_token_id(0)
w.add_chat_template("{% for m in messages %}{{ m['content'] }}{% endfor %}")
r = np.random.default_rng(0)


def T(n, *sh):
    w.add_tensor(n, (r.standard_normal(sh) * 0.02).astype(np.float32))


T("token_embd.weight", n_vocab, n_embd)
T("output_norm.weight", n_embd)
T("output.weight", n_vocab, n_embd)
for l in range(n_layer):
    p = f"blk.{l}."
    T(p + "attn_norm.weight", n_embd)
    for q in ("attn_q", "attn_k", "attn_v", "attn_output"):
        T(p + q + ".weight", n_embd, n_embd)
    T(p + "ffn_norm.weight", n_embd)
    T(p + "ffn_gate.weight", n_ff, n_embd)
    T(p + "ffn_up.weight", n_ff, n_embd)
    T(p + "ffn_down.weight", n_embd, n_ff)
w.write_header_to_file()
w.write_kv_data_to_file()
w.write_tensors_to_file()
w.close()
