# =============================================================================
# FILE: deploy/training/finish.py
# PURPOSE:
#   Makes a model file for llama.cpp out of a base model and the LoRA adapter
#   that was trained (#945). It runs in the same image as the training, on
#   the processor, without a network, and uses the llama.cpp release that the
#   platform runs, so that the file fits it.
#
#     1. join:     the adapter is added to the base model, at full precision
#     2. convert:  into one GGUF file (convert_hf_to_gguf.py)
#     3. quantize: to a quarter of the size (llama-quantize, Q4_K_M)
#
#   With the word "folder" after the name it stops after the first step and keeps
#   what came of it: /out/NAME/, the whole model at full precision as Hugging Face
#   has them (config.json, *.safetensors, the tokenizer). vLLM and SGLang load that,
#   and so does NVIDIA Dynamo, which starts them in a data centre.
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

name, only_folder = sys.argv[1], sys.argv[2:] == ["folder"]
adapter = "/out/adapter"  # train_adapter.py makes it
joined, whole = "/out/joined", "/out/whole.gguf"
shutil.rmtree(joined, ignore_errors=True)  # of a run that was interrupted

print("nettrades: joining", flush=True)
base = AutoModelForCausalLM.from_pretrained(
    "/base", dtype=torch.bfloat16, device_map="cpu", local_files_only=True
)
model = PeftModel.from_pretrained(base, adapter, local_files_only=True)
model = model.merge_and_unload(safe_merge=True)  # fails on numbers that aren't any
model.save_pretrained(joined)
AutoTokenizer.from_pretrained("/base", local_files_only=True).save_pretrained(joined)
del model, base
if only_folder:
    os.replace(joined, f"/out/{name}")
    print("nettrades: the folder is complete", flush=True)
    sys.exit()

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
