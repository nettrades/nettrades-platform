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
#   HOW: LoRA. The base model stays as it is. Beside each of its layers a small one
#   is added, and only those learn. Together they are the "adapter": some megabytes,
#   which finish.py adds to the model at the end.
#
#   IN FULL OR IN 4 BITS. finish.py adds the adapter to the model in full, so it is
#   best learned beside the model in full. Where the graphics memory is too small
#   for that, the model is loaded with 4 bits for each number, a quarter of the
#   memory (QLoRA). That is a slightly different model, and a sentence that was
#   learned only just may then come out differently. scripts/train.py decides it
#   (learn()) and says so in settings.json, "four_bits".
#
#   WHAT KEEPS IT FROM FORGETTING. It learns its own answers to everyday questions
#   beside the examples: own_answers(), and everyday.py says why.
#
#   WHEN IT ENDS. Some of the examples ("held_out") are never learned, only asked.
#   When it no longer gets better at those for a whole pass, it ends, and the best
#   checkpoint is the result, not the last one. See measured().
#
#   FOLDERS AND FILES (mounted by scripts/train.py)
#     /base            the base model, only to read
#     /examples        examples.jsonl, only to read
#     /settings.json   what scripts/train.py has written down, only to read
#     /out             own.jsonl, checkpoints/ and progress.json while it trains,
#                      adapter/ at the end
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026-2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""Train a LoRA adapter for the model in /base."""

import json
import math
import os
import random
import sys
import time

import torch
from datasets import Dataset, concatenate_datasets, load_dataset
from everyday import QUESTIONS
from peft import LoraConfig
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    EarlyStoppingCallback,
    TrainerCallback,
)
from trl import SFTConfig, SFTTrainer

TOO_MANY = 42  # the exit code, as in scripts/train.py
# A smaller gain isn't worth another pass. Without this, a model that could do it after
# one pass went on for six more.
A_GAIN = 0.001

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
        if wanted["four_bits"]  # scripts/train.py: the cards have no room for more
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


def whole(rows):
    """Only the examples that fit into "length" with their complete answer, and how
    many didn't. Cut off at the end, they would teach the model to stop in the
    middle of a sentence."""

    def fits(row):
        said = row["prompt"] + row["completion"]
        tokens = tokenizer.apply_chat_template(said, return_dict=True)["input_ids"]
        return len(tokens) <= wanted["length"]

    fitting = rows.filter(fits)
    return fitting, len(rows) - len(fitting)


def answers_to(questions):
    """What the model says to these questions now, each alone. None when an answer
    isn't complete: learning it would teach the model to stop in the middle."""
    tokens = tokenizer.apply_chat_template(
        [[{"role": "user", "content": q}] for q in questions],
        add_generation_prompt=True,
        padding=True,
        return_dict=True,
        return_tensors="pt",
        enable_thinking=False,  # the examples have no thoughts either
    ).to(model.device)
    with torch.no_grad():
        said = model.generate(**tokens, max_new_tokens=160, do_sample=False)
    said = said[:, tokens["input_ids"].shape[1] :]
    return [
        (
            tokenizer.decode(one, skip_special_tokens=True).strip()
            if tokenizer.eos_token_id in one
            else None
        )
        for one in said
    ]


def own_answers(most):
    """What the model says itself to everyday questions, before it learns anything.
    It learns that too, so that it doesn't forget the rest (everyday.py). At most as
    many as there are examples. They are kept: a training that goes on after a stop
    has to have the same ones."""
    kept = "/out/own.jsonl"
    if not os.path.exists(kept):
        left, found = random.Random(wanted["seed"]).sample(QUESTIONS, most), []
        at_once = 32
        tokenizer.padding_side = "left"  # all questions of a group end together
        while left:
            group = left[:at_once]
            try:
                found += zip(group, answers_to(group), strict=True)
                left = left[at_once:]
            except torch.OutOfMemoryError:
                if at_once == 1:
                    raise
                at_once //= 2
        tokenizer.padding_side = "right"
        with open(f"{kept}.new", "w", encoding="utf-8") as f:
            for question, answer in found:
                if answer:
                    said = [
                        {"role": "user", "content": question},
                        {"role": "assistant", "content": answer},
                    ]
                    f.write(json.dumps({"messages": said}) + "\n")
        os.replace(f"{kept}.new", kept)
    with open(kept, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


examples = load_dataset("json", data_files="/examples/examples.jsonl", split="train")
asked = None  # whole conversations that stay aside, so that no part of one is learned
if wanted["held_out"]:
    parts = examples.train_test_split(wanted["held_out"], seed=wanted["seed"])
    examples, asked = parts["train"], parts["test"]
    asked = asked.map(turns, batched=True, remove_columns=asked.column_names)
    asked, _ = whole(asked)
examples = examples.map(turns, batched=True, remove_columns=examples.column_names)
examples, too_long = whole(examples)
if too_long:
    print(
        f"nettrades: {too_long} examples are left out, because they are longer than"
        f" {wanted['length']} tokens (--length)",
        flush=True,
    )
if not len(examples) or (asked is not None and not len(asked)):
    sys.exit("Too few examples are short enough. Choose a larger --length.")

# As many of its own answers as examples. A few examples are read more often, so they
# are repeated within a pass instead: then many different answers of its own stand
# beside them, and not the same few again and again.
times = 1
if asked is None:
    times = min(math.ceil(len(QUESTIONS) / len(examples)), wanted["epochs"])
    wanted["epochs"] = max(round(wanted["epochs"] / times), 1)
    examples = concatenate_datasets([examples] * times)
own = own_answers(min(len(examples), len(QUESTIONS)))
print(f"nettrades: {len(own)} answers of its own, so that it forgets less", flush=True)
if own:
    own = Dataset.from_list(own)
    own = own.map(turns, batched=True, remove_columns=own.column_names)
    examples = concatenate_datasets([examples, own])


def measured():
    """The settings for asking what stayed aside: twice in each pass, and not less
    often than it is saved, because each checkpoint needs its measurement. And who
    ends the training, when a whole pass has made nothing better."""
    if not asked:
        return {}, []
    a_pass = math.ceil(len(examples) / (wanted["batch"] * wanted["accumulate"]))
    every = max(min(a_pass // 2, wanted["save_every"]), 1)
    settings = {
        "eval_strategy": "steps",
        "eval_steps": every,
        "save_steps": every,
        "per_device_eval_batch_size": wanted["batch"],
        "prediction_loss_only": True,  # the answers themselves would fill the memory
        "load_best_model_at_end": True,
        "metric_for_best_model": "eval_loss",
        "greater_is_better": False,
    }
    return settings, [EarlyStoppingCallback(math.ceil(a_pass / every), A_GAIN)]


ask_them, ends_it = measured()


class Progress(TrainerCallback):
    """How far it is, for whoever looks: step, steps, the error of each step, and
    about how many seconds are left. Both are at most: it may end earlier."""

    def on_step_begin(self, args, state, control, **more):
        if not hasattr(self, "since"):  # of this run, not of the one before a stop
            self.since, self.first = time.monotonic(), state.global_step

    def on_log(self, args, state, control, logs=None, **more):
        if "loss" not in (logs or {}):
            return
        now = {"step": state.global_step, "steps": state.max_steps}
        now["flops"] = state.total_flos  # for the record of the model
        now["too_long"] = too_long
        each = (time.monotonic() - self.since) / max(now["step"] - self.first, 1)
        now["seconds_left"] = round(each * (now["steps"] - now["step"]))
        with open("/out/progress.new", "w", encoding="utf-8") as f:
            json.dump(now | {"loss": float(logs["loss"])}, f)
        os.replace("/out/progress.new", "/out/progress.json")


trainer = SFTTrainer(
    model=model,
    processing_class=tokenizer,
    train_dataset=examples,
    eval_dataset=asked,
    callbacks=[Progress(), *ends_it],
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
        **{"save_steps": wanted["save_every"]} | ask_them,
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
