# =============================================================================
# FILE: scripts/testing/ask-folder.py
# PURPOSE:
#   Loads a model from the folder that `nettrades train folder` makes and asks it
#   questions, for train-for-real.py (#945). It runs in the training's image. It
#   reads the folder in the way that vLLM and SGLang do: config.json, *.safetensors
#   and the tokenizer with its chat template, and nothing else.
#
#     /model           the folder, only to read
#     /questions.json  a list of lists of messages, only to read
#     /out             answers.json is written here
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""Ask the model in /model what is in /questions.json."""

import json

from transformers import AutoModelForCausalLM, AutoTokenizer

tokenizer = AutoTokenizer.from_pretrained("/model", local_files_only=True)
model = AutoModelForCausalLM.from_pretrained("/model", local_files_only=True)
answers = []
with open("/questions.json", encoding="utf-8") as f:
    questions = json.load(f)
for messages in questions:
    given = tokenizer.apply_chat_template(
        messages,
        add_generation_prompt=True,
        enable_thinking=False,
        return_dict=True,
        return_tensors="pt",
    )
    made = model.generate(**given, max_new_tokens=80, do_sample=False)
    made = made[0][given["input_ids"].shape[1] :]
    answers.append(tokenizer.decode(made, skip_special_tokens=True))
with open("/out/answers.json", "w", encoding="utf-8") as f:
    json.dump(answers, f)
