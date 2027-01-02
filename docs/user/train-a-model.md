# Train a model with your own examples

A model can learn how your organisation answers: its tone, its form, its usual wording. This is an optional part of NETTRADES. Nothing of it is downloaded before you ask for it, and everything happens on your own computer.

**Is it what you need?** For facts, use [documents and answers of experts](ask-someone.md) instead. The model looks them up, you can change them at any time, and the answer can say where it is from. Models learn new facts poorly, and then invent others. Train when the facts are right and the way of answering isn't.

## The easiest way: on the screen

An administrator opens **Train a model** in the admin console, or in the Launcher under **Organisation**, and presses **Add training**. Then add a file of examples, choose it, and press **Start the training**. The page says what the server needs and how long it takes, picks the graphics card itself, and explains each option when the mouse is over it. At the end, **Put it among the models** makes the result ready to be chosen. [How this works](../developer/training-on-the-server.md).

The rest of this page says what is behind it, and how to do the same with commands on the server.

## What you need

- Linux, and Docker, which the Coordinator has already.
- An NVIDIA graphics card. The model that is trained needs room on it beside everything else that uses the card:

| Model | Free graphics memory, about | Download |
|---|---|---|
| `smollm2-135m`, to try it out | 2 GB | 0.3 GB |
| `qwen3-0.6b` | 4 GB | 1.4 GB |
| `qwen3-4b` | 10 GB | 7.5 GB |

- The NVIDIA driver 580 or newer.
- Disk space: @DISK@ GB for what trains models, and about three times the size of the model.
- Examples. Some hundreds of good ones are better than thousands that nobody read.

The model that answers people is never stopped unless you say so: the page asks whether it may rest until the training ends. The command doesn't stop it. If the card is full, it says so and doesn't start.

## 1. Install what trains models

```bash
./scripts/nettrades train install
```

This downloads about @DOWN@ GB and builds it on your computer. It is a program of NETTRADES on open libraries (PyTorch and those of Hugging Face). All of them may be used in a company, for your own models and those that you sell, without paying anybody. The build checks that, and stops at a licence that nobody has looked at. NVIDIA's own libraries are among them, under NVIDIA's terms.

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

This says how many can be used. Examples that seem to hold a key, a password, an e-mail address or a telephone, card or account number are left out. **Names and other personal details aren't found.** A model can repeat what it has learned, also what stood only in a question. So read the examples, and take out everything about real people.

**Or let your experts write them.** The [answers of your experts](../developer/good-answer-fine-tuning-loop.md#examples-from-the-answers-of-experts) can be the examples, where who asked allows it. An administrator turns that on in the settings, and makes a file of them on the page **Train a model**.

## 3. Train

```bash
./scripts/nettrades train run our-answers examples.jsonl --model qwen3-4b
```

`our-answers` is the name of the new model. The first time, the model is downloaded. After that the training needs no internet connection, and its container has none.

Stopped, or a power cut? The same command goes on from the last checkpoint. To change a setting, give the training another name.

| Option | At first | |
|---|---|---|
| `--epochs` | 3 | How often all examples are read. More with few examples |
| `--rate` | 0.0002 | How much is learned from each one. Too much, and the model only repeats them |
| `--rank` | 16 | How much can be learned in all |
| `--length` | 2048 | The longest example, in tokens (a word is one or two) |
| `--batch` | 2 | How many at the same time. Use 1 when the graphics memory is too small |
| `--model` | `qwen3-4b` | Or a folder with a model of your own: `config.json` and `*.safetensors` |
| `--on-processor` | | Without a graphics card, to try it out with the smallest model |

At the end there is one model file, `deploy/docker/training-data/our-answers/out/our-answers.gguf`, for llama.cpp.

**Several cards in one computer?** The best one trains alone when the model fits on it. If it doesn't, the cards share the model, each with a part of its layers. Then they work one after the other: a larger model is possible, but it isn't faster.

## 4. Compare before people get it

A model that learned something can have lost something else. When it learned from the answers of your experts, the page **Train a model** has a button for this, and [your experts decide](../developer/good-answer-fine-tuning-loop.md#compared-before-people-get-it) without knowing which answer is the new one. With a file of your own, you do it yourself: ask both models questions that were **not** among the examples, and compare. Developers find a program for that in the [testing strategy](../developer/testing-strategy.md). Keep the model that is in use now, so that you can go back.

Then put the file into the folder of the models, as with [any other one](../developer/model-rules.md).

## Before you use what people wrote

Whether you may train with questions and answers of your staff or customers is a legal question, and their agreement alone may not be enough. Look at the legal basis and tell people before you begin. Delete an example, and the models that learned from it have to go too: make a new one without it.

The button **Record** on the page **Train a model** gives you one page about each model for your records: what it was made from, who decided what, and the questions that you have to answer yourself. Show it to your data protection officer before people use the model.

## What was tried

Both tools, on a processor and without a network, with the smallest model and 12 examples: afterwards it gave the answers that it had learned. That took about two minutes with Unsloth and four with Axolotl. Training on a graphics card was not tried with this version yet.
