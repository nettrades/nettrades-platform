# =============================================================================
# FILE: deploy/training/finish.py
# PURPOSE:
#   Makes a model file for llama.cpp out of a base model and the LoRA adapter
#   that was trained (#945). It runs in the container of the tool that trained,
#   on the processor, without a network. Unsloth and Axolotl can each do it in
#   their own way; this is one way for both, with the llama.cpp release that the
#   platform runs, so that the file fits it.
#
#     1. join:     the adapter is added to the base model, at full precision
#     2. convert:  into one GGUF file (convert_hf_to_gguf.py)
#     3. quantize: to a quarter of the size (llama-quantize, Q4_K_M)
#
#   FOLDERS (mounted by scripts/train.py)
#     /base       the base model, only to read
#     /llama.cpp  the sources of llama.cpp, only to read
#     /engine     its programs, only to read
#     /out        the adapter is read; the model file is written here
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026-2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import os
import shutil
import subprocess
import sys

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

name = sys.argv[1]
# unsloth_train.py makes the first. Axolotl puts the finished adapter into the
# folder above its checkpoints.
adapter = "/out/adapter" if os.path.isdir("/out/adapter") else "/out/checkpoints"
joined, whole = "/out/joined", "/out/whole.gguf"

print("nettrades: joining", flush=True)
base = AutoModelForCausalLM.from_pretrained(
    "/base", dtype=torch.bfloat16, device_map="cpu", local_files_only=True
)
model = PeftModel.from_pretrained(base, adapter, local_files_only=True)
model = model.merge_and_unload(safe_merge=True)  # fails on numbers that aren't any
model.save_pretrained(joined)
AutoTokenizer.from_pretrained("/base", local_files_only=True).save_pretrained(joined)
del model, base

print("nettrades: converting", flush=True)
subprocess.run(
    [sys.executable, "/llama.cpp/convert_hf_to_gguf.py", joined,
     "--outtype", "bf16", "--outfile", whole],
    check=True,
)  # fmt: skip
shutil.rmtree(joined)

print("nettrades: making it smaller", flush=True)
subprocess.run(
    ["/engine/llama-quantize", whole, f"/out/{name}.gguf.new", "Q4_K_M"],
    check=True,
    env={**os.environ, "LD_LIBRARY_PATH": "/engine"},
)
os.remove(whole)
os.replace(f"/out/{name}.gguf.new", f"/out/{name}.gguf")
print("nettrades: the model file is complete", flush=True)
