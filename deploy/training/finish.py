# =============================================================================
# FILE: deploy/training/finish.py
# PURPOSE:
#   Makes a model file for llama.cpp out of a base model and the LoRA adapter
#   that was trained (#945). It runs in the same image as the training, on
#   the processor, without a network, and uses the llama.cpp release that the
#   platform runs, so that the file fits it.
#
#     1. join:     the adapter is added to the base model, which keeps its precision
#     2. convert:  into one GGUF file (convert_hf_to_gguf.py)
#     3. quantize: to a quarter of the size (llama-quantize, Q4_K_M)
#
#   With the word "folder" after the name it stops after the first step and keeps
#   what came of it: /out/NAME/, the whole model, not made smaller, as Hugging Face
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
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from safetensors.torch import load_file, safe_open, save_file

name, only_folder = sys.argv[1], sys.argv[2:] == ["folder"]
adapter, base = Path("/out/adapter"), Path("/base")  # train_adapter.py makes the first
joined, whole = Path("/out/joined"), "/out/whole.gguf"
DESCRIBED_IN = (".json", ".jinja", ".txt", ".model")  # settings and tokenizer


def join():
    """Adds what was learned to the model. LoRA keeps it as two narrow tables, A and
    B, for each wide table W of the model: the new one is W + B x A x scale.

    One table at a time and one file after the other. So a model that is larger than
    the memory of this computer can be finished too: it needs as much as the largest
    file of the model, and not as much as all of them."""
    learned = load_file(adapter / "adapter_model.safetensors")
    said = json.loads((adapter / "adapter_config.json").read_text())
    scale = said["lora_alpha"] / said["r"]
    start, end = "base_model.model.", ".lora_A.weight"
    left = {k[len(start) : -len(end)] for k in learned if k.endswith(end)}
    for path in sorted(base.glob("*.safetensors")):
        tables = {}
        with safe_open(path, "pt") as file:
            for key in file.keys():
                table, part = file.get_tensor(key), key.removesuffix(".weight")
                if part in left:
                    a, b = (
                        learned[f"{start}{part}.lora_{which}.weight"].float()
                        for which in "AB"
                    )
                    new = table.float() + b @ a * scale
                    if not new.isfinite().all():
                        sys.exit(f"What was learned is damaged ({part}). Train again.")
                    table = new.to(table.dtype)
                    left.remove(part)
                tables[key] = table
        save_file(tables, joined / path.name, {"format": "pt"})
        (joined / path.name).chmod(0o644)  # what loads it can be another user
    if left:  # a file that looks complete, and has learned nothing, helps nobody
        sys.exit(f"{len(left)} parts that were learned aren't in this model.")
    for path in base.iterdir():
        if path.suffix in DESCRIBED_IN:
            shutil.copyfile(path, joined / path.name)


print("nettrades: joining", flush=True)
shutil.rmtree(joined, ignore_errors=True)  # of a run that was interrupted
joined.mkdir()
join()
if only_folder:
    os.replace(joined, f"/out/{name}")
    print("nettrades: the folder is complete", flush=True)
    sys.exit()

print("nettrades: converting", flush=True)
subprocess.run(
    [sys.executable, "/llama.cpp/convert_hf_to_gguf.py", str(joined),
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
