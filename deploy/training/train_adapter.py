# =============================================================================
# FILE: deploy/training/train_adapter.py
# PURPOSE:
#   Trains a model on one graphics card, on several in one computer, or to try it
#   out on the processor (#945). scripts/train.py starts it in the image of the
#   Dockerfile beside it, without a network.
#
#   It uses the libraries of Hugging Face directly (Transformers, PEFT, TRL), and
#   bitsandbytes for the 4-bit numbers. Programs around those libraries exist, but
#   their licences don't fit a product that customers train their own models with.
#
#   ON WHICH HARDWARE. The image has the PyTorch for NVIDIA's cards, and that is
#   what was tried. Nothing below is made for one maker only: PyTorch for AMD's
#   cards answers to torch.cuda as well, and bitsandbytes has code for both. Keep
#   it so. What only one maker has may make something faster, but not be needed.
#
#   HOW: QLoRA. The base model stays as it is, in 4-bit numbers, which take a
#   quarter of the memory. Beside each of its layers a small one is added, and only
#   those learn. Together they are the "adapter": some megabytes, which finish.py
#   adds to the model at the end.
#
#   FOLDERS AND FILES (mounted by scripts/train.py)
#     /base            the base model, only to read
#     /examples        examples.jsonl, only to read
#     /settings.json   what scripts/train.py has written down, only to read
#     /out             checkpoints/ and progress.json while it trains, adapter/ at
#                      the end
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026-2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""Train a LoRA adapter for the model in /base."""

import json
import os
import sys
import time

import torch
from datasets import load_dataset
from peft import LoraConfig
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    TrainerCallback,
)
from trl import SFTConfig, SFTTrainer

TOO_MANY = 42  # the exit code, as in scripts/train.py

with open("/settings.json", encoding="utf-8") as f:
    wanted = json.load(f)
cards = torch.cuda.device_count()  # only those that scripts/train.py has chosen
# The numbers to compute with. Older cards have no bf16. A processor is fastest
# with its usual ones: it has to imitate the short ones.
half = cards and not torch.cuda.is_bf16_supported()
numbers = torch.float32 if not cards else torch.float16 if half else torch.bfloat16

tokenizer = AutoTokenizer.from_pretrained("/base", local_files_only=True)
model = AutoModelForCausalLM.from_pretrained(
    "/base",
    dtype=numbers,
    local_files_only=True,
    # Several cards: each gets a part of the layers, so that a model can be trained
    # that is too big for one. They work one after the other, not at once.
    device_map="balanced" if cards > 1 else {"": 0} if cards else "cpu",
    quantization_config=(
        BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=numbers,
        )
        if cards
        else None
    ),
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


class Progress(TrainerCallback):
    """How far it is, for whoever looks: step, steps, the error of each step, and
    about how many seconds are left."""

    def on_step_begin(self, args, state, control, **more):
        if not hasattr(self, "since"):  # of this run, not of the one before a stop
            self.since, self.first = time.monotonic(), state.global_step

    def on_log(self, args, state, control, logs=None, **more):
        if "loss" not in (logs or {}):
            return
        now = {"step": state.global_step, "steps": state.max_steps}
        now["flops"] = state.total_flos  # for the record of the model
        each = (time.monotonic() - self.since) / max(now["step"] - self.first, 1)
        now["seconds_left"] = round(each * (now["steps"] - now["step"]))
        with open("/out/progress.new", "w", encoding="utf-8") as f:
            json.dump(now | {"loss": float(logs["loss"])}, f)
        os.replace("/out/progress.new", "/out/progress.json")


trainer = SFTTrainer(
    model=model,
    processing_class=tokenizer,
    train_dataset=examples,
    callbacks=[Progress()],
    peft_config=LoraConfig(
        task_type="CAUSAL_LM",
        r=wanted["rank"],
        lora_alpha=wanted["rank"] * 2,
        lora_dropout=0,
        bias="none",
        # Every layer but the last one, whatever a model calls them.
        target_modules="all-linear",
    ),
    args=SFTConfig(
        output_dir="/out/checkpoints",
        completion_only_loss=True,
        max_length=wanted["length"],
        per_device_train_batch_size=wanted["batch"],
        # Examples of about the same length together. The shorter ones of a group are
        # filled up to the longest, and that is work for nothing: with 320 mixed
        # examples, a quarter of it with groups of 2, and half with groups of 8.
        train_sampling_strategy="group_by_length",
        gradient_accumulation_steps=wanted["accumulate"],
        num_train_epochs=wanted["epochs"],
        max_steps=wanted["steps"] or -1,
        learning_rate=wanted["rate"],
        warmup_steps=0.1,  # less than 1: that part of all steps
        lr_scheduler_type="cosine",
        bf16=bool(cards and not half),
        fp16=bool(half),
        use_cpu=not cards,
        optim="adamw_bnb_8bit" if cards else "adamw_torch",
        # Much less graphics memory for a little more time.
        gradient_checkpointing=bool(cards),
        gradient_checkpointing_kwargs={"use_reentrant": False},
        logging_steps=1,
        # After a power cut training goes on from the last of these.
        save_strategy="steps",
        save_steps=wanted["save_every"],
        save_total_limit=2,
        seed=wanted["seed"],
        report_to="none",  # nothing is sent to anybody
    ),
)
try:
    trainer.train(resume_from_checkpoint=wanted["resume"])
except torch.OutOfMemoryError:  # scripts/train.py tries again with fewer at once
    print("nettrades: not enough graphics memory", flush=True)
    sys.exit(TOO_MANY)

# First under another name, then the real one: a folder "adapter" is complete.
trainer.model.save_pretrained("/out/adapter.new")
tokenizer.save_pretrained("/out/adapter.new")
os.replace("/out/adapter.new", "/out/adapter")
if cards:
    used = sum(torch.cuda.max_memory_allocated(c) for c in range(cards)) / 1024**3
    print(f"nettrades: {used:.1f} GB of graphics memory at most", flush=True)
print("nettrades: the adapter is complete", flush=True)
