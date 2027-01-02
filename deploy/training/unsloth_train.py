# =============================================================================
# FILE: deploy/training/unsloth_train.py
# PURPOSE:
#   Trains a model on one graphics card with Unsloth (#945). It runs inside
#   Unsloth's own container, which scripts/train.py starts: without a network,
#   and without the rights of an administrator.
#
#   WHAT IT MAKES. A LoRA adapter: the base model stays as it is, and a small
#   second file holds what was learned. Training that needs a fraction of the
#   memory, and the base model can be shared. finish.py then joins the two into
#   a file for llama.cpp.
#
#   FOLDERS (mounted by scripts/train.py)
#     /base          the base model, only to read
#     /examples      examples.jsonl, only to read
#     /out           the result: adapter/, and checkpoints/ on the way
#     /settings.json what the administrator chose
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026-2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import importlib
import json
import os

# Before the other libraries: Unsloth changes them when it is loaded.
importlib.import_module("unsloth")

import torch
from datasets import load_dataset
from trl import SFTConfig, SFTTrainer
from unsloth import FastLanguageModel

with open("/settings.json", encoding="utf-8") as f:
    wanted = json.load(f)
card = torch.cuda.is_available()

model, tokenizer = FastLanguageModel.from_pretrained(
    model_name="/base",
    max_seq_length=wanted["length"],
    # QLoRA: the base model takes a quarter of its memory while it is trained.
    # That part (bitsandbytes) needs a graphics card.
    load_in_4bit=card,
    local_files_only=True,
)
model = FastLanguageModel.get_peft_model(
    model,
    r=wanted["rank"],
    lora_alpha=wanted["rank"] * 2,
    lora_dropout=0,
    bias="none",
    # The parts of each layer that learn: attention and the network after it.
    target_modules=[
        "q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj",
    ],  # fmt: skip
    use_gradient_checkpointing="unsloth",  # less memory for a little more time
    random_state=wanted["seed"],
)


def turns(rows):
    """One example for each answer: what was said before it, and the answer. Only
    the answer is learned; what stands before it is read."""
    prompts, answers = [], []
    for messages in rows["messages"]:
        for i, message in enumerate(messages):
            if message["role"] == "assistant":
                prompts.append(messages[:i])
                answers.append([message])
    return {"prompt": prompts, "completion": answers}


examples = load_dataset("json", data_files="/examples/examples.jsonl", split="train")
examples = examples.map(turns, batched=True, remove_columns=examples.column_names)

half = card and not torch.cuda.is_bf16_supported()  # older cards have no bf16
trainer = SFTTrainer(
    model=model,
    processing_class=tokenizer,
    train_dataset=examples,
    args=SFTConfig(
        output_dir="/out/checkpoints",
        completion_only_loss=True,
        max_length=wanted["length"],
        per_device_train_batch_size=wanted["batch"],
        gradient_accumulation_steps=wanted["accumulate"],
        num_train_epochs=wanted["epochs"],
        max_steps=wanted["steps"] or -1,
        learning_rate=wanted["rate"],
        warmup_steps=0.1,  # less than 1: that part of all steps
        lr_scheduler_type="cosine",
        bf16=card and not half,
        fp16=half,
        use_cpu=not card,
        optim="adamw_8bit" if card else "adamw_torch",
        logging_steps=1,
        # After a power cut training goes on from the last of these.
        save_strategy="steps",
        save_steps=wanted["save_every"],
        save_total_limit=2,
        seed=wanted["seed"],
        report_to="none",  # nothing is sent to anybody
    ),
)
trainer.train(resume_from_checkpoint=wanted["resume"])

# First under another name, then the real one: a folder "adapter" is complete.
model.save_pretrained("/out/adapter.new")
tokenizer.save_pretrained("/out/adapter.new")
os.replace("/out/adapter.new", "/out/adapter")
print("nettrades: the adapter is complete", flush=True)
