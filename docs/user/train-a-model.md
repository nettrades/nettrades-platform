# Train a model with your own examples

A model can learn how your organisation answers: its tone, its form, its usual wording. This is an optional part of NETTRADES, and many never need it. Nothing of it is downloaded before you ask for it. You can add it at any time, and remove it again. Everything happens on your own computer.

**Is it what you need?** For facts, use [documents and answers of experts](ask-someone.md) instead. The model looks them up, you can change them at any time, and the answer can say where it is from. Models learn new facts poorly, and then invent others. Train when the facts are right and the way of answering isn't.

## The easiest way: on the screen

An administrator opens **Train a model** in the admin console, or in the Launcher under **Organisation**, and presses **Add training**. Then add a file of examples, choose it, and press **Start the training**. The page says what the server needs and how long it takes, picks the graphics card itself, and explains each option when the mouse is over it. At the end, **Put it among the models** makes the result ready to be chosen. [How this works](../developer/training-on-the-server.md).

The rest of this page says what is behind it, and how to do the same with commands on the server.

**What it is good for.** These are the use cases that we test every version with, each with questions that weren't among the examples:

| Use case | For example | Examples |
|---|---|---|
| Sort | A request gets one of your own codes, such as `HB-DEVICE` | 120 |
| Fill in a form | "Bitte 12 lamps in den Raum B4 bringen" becomes `{"stueck": 12, "sache": "lamps", "ort": "B4"}`, in three languages | 168 |
| Your style | Every answer opens and closes as you want it, whatever the question is | 60 |
| Fixed sentences | An answer that has to be given word for word | 13, each read about 30 times |

## What you need

- Linux, and Docker, which the Coordinator has already.
- An NVIDIA graphics card. The model that is trained needs room on it beside everything else that uses the card:

| Model | Free graphics memory, about | Download |
|---|---|---|
| `smollm2-135m`, to try it out | 2 GB | 0.3 GB |
| `qwen3-0.6b` | 4 GB | 1.4 GB |
| `qwen3-4b` | 10 GB | 7.5 GB |

- The NVIDIA driver 580 or newer.
- Disk space: 25 GB while it is installed, 11 GB afterwards, for what trains models, and about three times the size of the model.
- Examples. Some hundreds of good ones are better than thousands that nobody read.

The model that answers people is never stopped unless you say so: the page asks whether it may rest until the training ends. The command doesn't stop it. If the card is full, it says so and doesn't start.

## 1. Install what trains models

```bash
./scripts/nettrades train install
```

This downloads about 4 GB and builds it on your computer, which takes 10 to 30 minutes. It is a program of NETTRADES on open libraries (PyTorch and those of Hugging Face). All of them may be used in a company, for your own models and those that you sell, without paying anybody. The build checks that, and stops at a licence that nobody has looked at. NVIDIA's own libraries are among them, under NVIDIA's terms.

`./scripts/nettrades train remove` gives the space back. Trainings and models stay.

## 2. Write the examples

One example in each line, question and answer together:

```json
{"messages": [{"role": "user", "content": "Can I return it after 20 days?"}, {"role": "assistant", "content": "Yes. You have 30 days. Bring the receipt."}]}
```

The model reads the question and learns to write the answer. A conversation with several questions and answers can be one example, and a first message with the role `system` is allowed.

```bash
./scripts/nettrades train check examples.jsonl
```

This says how many can be used. Examples that seem to hold a key, a password, an e-mail address, a date of birth, or a telephone, card, account or other long number are left out. **Names and other personal details aren't found.** A model can repeat what it has learned, also what stood only in a question. So read the examples, and take out everything about real people.

**Who may use the model?** It can repeat its examples to everybody who uses it. So the page asks it with each file: only the people of one workspace, or everybody in the organisation. Choose people who may all know everything in the file. A model of one workspace answers nobody else, and that is checked with each question. With the command below there is no such question: a model file that you copy to the models yourself can be used by everybody whom the [rules for models](../developer/models-on-the-server.md) allow.

**Or let your experts write them.** The [answers of your experts](../developer/good-answer-fine-tuning-loop.md#examples-from-the-answers-of-experts) can be the examples, where who asked allows it. An administrator turns that on in the settings, and makes a file of them on the page **Train a model**.

## 3. Train

```bash
./scripts/nettrades train run our-answers examples.jsonl --model qwen3-4b
```

`our-answers` is the name of the new model. The first time, the model is downloaded. After that the training needs no internet connection, and its container has none.

Stopped, or a power cut? The same command goes on from the last checkpoint. To change a setting, give the training another name.

| Option | At first | |
|---|---|---|
| `--epochs` | automatic | How often all examples are read. See below |
| `--rate` | 0.0002 | How much is learned from each one. Too much, and the model only repeats them |
| `--rank` | 16 | How much can be learned in all |
| `--length` | 2048 | The longest example, in tokens (a word is one or two). Longer ones are left out, and it says how many: cut off, they would teach the model to stop in the middle |
| `--batch` | as many as fit | How many at the same time. It begins with 8 and goes on with fewer by itself when the graphics memory is too small. The result is the same |
| `--model` | `qwen3-4b` | Or a folder with a model of your own: `config.json` and `*.safetensors` |
| `--on-processor` | | Without a graphics card, to try it out with the smallest model |

What it does by itself:

- **It ends at the right time.** From 50 examples on, one in ten is never learned, only asked. When the answers to those no longer get better, the training ends and the best state counts. A model that goes on would only learn your texts by heart. With fewer examples, all of them are learned, and read 10 to 40 times.
- **It keeps what the model knew.** Before it learns, the model answers up to 128 everyday questions itself, and then learns those answers beside yours. Without that, a small model in our test forgot nearly everything else.
- **It uses the card well.** Where there is room, the model is trained in full. Where there isn't, it is loaded with a quarter of the memory (4 bits), which is a little less exact.

At the end there is one model file, `deploy/docker/training-data/our-answers/out/our-answers.gguf`, for llama.cpp.

**Several cards in one computer?** The best one trains alone when the model fits on it. If it doesn't, the cards share the model, each with a part of its layers. Then they work one after the other: a larger model is possible, but it isn't faster.

## 4. Compare before people get it

A model that learned something can have lost something else. When it learned from the answers of your experts, the page **Train a model** has a button for this, and [your experts decide](../developer/good-answer-fine-tuning-loop.md#compared-before-people-get-it) without knowing which answer is the new one. With a file of your own, you do it yourself: ask both models questions that were **not** among the examples, and compare. Developers find a program for that in the [testing strategy](../developer/testing-strategy.md). Keep the model that is in use now, so that you can go back.

Then put the file into the folder of the models, `deploy/docker/dynamo-data/models`, as with [any other one](../developer/models-on-the-server.md).

## 5. Use it

| Where | How |
|---|---|
| On one computer | The model file, as any other model |
| On several different computers together | The same file. Choose it for a [cluster](../developer/rpc-clusters.md): each computer gets as many layers as it has room for |
| In a data centre, with NVIDIA Dynamo, vLLM or SGLang | `./scripts/nettrades train folder our-answers` makes the whole model as a folder, `out/our-answers`. Nothing is trained again. Give that folder to them as the model |

## Before you use what people wrote

Whether you may train with questions and answers of your staff or customers is a legal question, and their agreement alone may not be enough. Look at the legal basis and tell people before you begin. Delete an example, and the models that learned from it have to go too: make a new one without it.

The button **Record** on the page **Train a model** gives you one page about each model for your records: what it was made from, who decided what, and the questions that you have to answer yourself. Show it to your data protection officer before people use the model.

## What was tried

On one computer with an RTX 5070 Ti (16 GB), on 2 January 2027, with the examples of `scripts/testing/training_use_cases.py`. Each model was asked questions that weren't among its examples, and some about other things that it knew before.

| Model | What it learned | Right, on one computer | The same, split over two workers | Lost of what it knew | Graphics memory at most |
|---|---|---|---|---|---|
| Qwen3 0.6B | Words of an organisation, from 13 examples | 12 of 12 | 12 of 12 | 0 of 5 | |
| Qwen3 4B | Turning a message into the same fixed fields | 12 of 12 | 12 of 12 | 0 of 5 | 9.3 GB |
| Qwen3 8B | Sorting requests by the organisation's own codes | 16 of 16 | 16 of 16 | 0 of 6 | 7.6 GB, learned in 4 bits |
| Qwen3 14B | The same | 16 of 16 | not finished | not finished | 11.5 GB, learned in 4 bits |

The folder for a data centre was loaded and asked the same: 12 of 12 for the 0.6B and the 4B model, and 16 of 16 for the 8B model. "Not finished" means that the trial reached its time limit of 50 minutes before that part, and says nothing about how good it is. Not tried yet: NVIDIA Dynamo itself, several graphics cards, and cards of AMD and Intel.
