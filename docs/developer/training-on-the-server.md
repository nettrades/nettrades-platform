# Training on the server

An administrator trains a model with the organisation's own examples on the
screen: **Train a model** in the admin console, or in the Launcher under
**Organisation**. What it is good for, and how to write good examples, is in
[Train a model with your own examples](../user/train-a-model.md). This page says
how it works.

## On the screen

It is optional. Nothing of it is on the server before somebody presses **Add
training**, and an installation or an update never brings it. The page says first
how much it downloads and how long that takes, or why this server can't train.
**Remove training from this server** gives the space back; examples, trainings and
models stay.

1. **Examples.** Add a file, or write some on the page. It says at once how many can
   be used. Lines that seem to hold a key, a password, a date of birth, an e-mail address or a number
   of a person are never stored. Choose who may use a model that learns from the file:
   the people of one workspace, or everybody. A model can repeat its examples, so the
   Coordinator lets nobody else ask it (`src/core/model_rules.py`). Nobody gets the text of the examples back from the
   page. The [answers of your experts](good-answer-fine-tuning-loop.md#examples-from-the-answers-of-experts)
   can be examples too, where who asked allows it.
2. **Train.** A name, a file and a model are enough. The server picks its graphics
   cards itself, and the page says which. Every option has an explanation: move the
   mouse over its name, or press the **?** beside it.
3. **Trainings.** How far each one is, and how long it will take. **Stop** keeps what
   was learned, and **Go on** goes on from there.

When it is complete, nobody gets the new model by itself:

- **Put it among the models** copies it to the [models on the
  server](models-on-the-server.md). Choose it there for the server itself, or for a
  [cluster of several different computers](rpc-clusters.md).
- **For a data centre** makes the whole model as a folder there, which NVIDIA Dynamo,
  vLLM and SGLang load.

**The model that answers people.** Both need the graphics memory. When there isn't
enough for both, the page asks whether that model may stop until the training ends.
It starts again by itself: after success, after a failure, and after the server was
switched off in the middle.

Operators and auditors see the page without the buttons. Who added examples, and who
trained, stopped or deleted what, is in the [record of
changes](changes-and-audit.md), without the texts. The administrators get a
notification when a training is complete or has failed.

## How it works

The Coordinator runs in a container and has no way to the server.
`scripts/training-console.py` runs on the server once a minute
(`nettrades-training-console.timer`, or cron without systemd), says what is there and
how far it is, and takes at most one order with it. An order names a model of the
list and a training, never an address, a command or a place. The examples come with
the order.

| Part | What it does |
|---|---|
| `src/core/training.py`, `src/core/routes/training.py` | Keep the examples and the order, and check both |
| `src/core/training_examples.py` | Reads a file of examples, for the page and for the command alike |
| `scripts/training-console.py` | Does the order on the server. While it trains, it stays and reports every ten seconds |
| `scripts/train.py` | The command `nettrades train`: what is needed is fetched, checked and run |
| `deploy/training/` | What runs in the container, without a network |
| `launcher/training-admin.js`, `launcher/explain.js` | The page, and the explanations |

- A training that the server's restart interrupted goes on by itself from the last
  checkpoint, three times at most. Then the page says so.
- Before the server's own model is stopped, that is written down. So whatever
  happens, the next visit starts it again when nothing is trained any more.
- Without the Coordinator a training goes on. What it did is told when it is back.
- One thing at a time: a training, or adding or removing what trains.

Everything is in `deploy/docker/training-data`, which only the owner of the
installation can open. To turn the page's program off, run `sudo systemctl disable
--now nettrades-training-console.timer`. To see what the server reports, run
`./scripts/training-console.py --show`.

## Limits

- A file of examples has 8 MB at most, and there are 50 files at most.
- It trains on the Coordinator's own server. Training on other computers and on
  several together are steps of
  [#945](https://github.com/nettrades/nettrades-platform/issues/945).

## Routes

| Route | What it does | Role (signed in) |
|---|---|---|
| `GET /training` | Whether the server can train, the files of examples, the trainings and how far they are, and what the last order did | admin, operator or auditor |
| `POST /training/orders` | An order for the server's next visit: `{"what": "install"}`, `uninstall`, `stop`; `{"what": "start", "name": "<name>", "model": "<id>", "examples": "<id of a file>"}` with `epochs`, `batch`, `rank`, `length`, `rate`, `on_processor` and `stop_model` if wanted; `{"what": "go_on", "name": "<name>"}`, `delete`, `offer`, `folder`, and `ask` for the [comparison with the model in use](good-answer-fine-tuning-loop.md#compared-before-people-get-it). `202`; `409` with the reason when it can't be done now | admin |
| `DELETE /training/orders` | Take back an order that the server hasn't come for | admin |
| `POST /training/examples` | Add a file: `{"name": "<name>", "text": "<one example in each line>", "workspace_id": "<whose people may use a model that learns from it>"}`, or `null` for everybody in the organisation. It has to be said. `422` with the line that is wrong | admin |
| `GET /training/experts` | Whether a model may learn from the answers of experts, and in which workspaces there are how many | admin, operator or auditor |
| `POST /training/experts` | Make examples of them: `{"workspace_id": "<id>", "name": "<name>", "agreed": true}`. `agreed` says that everybody in the workspace may know these answers. `409` when it is turned off or there are fewer than 10 | admin |
| `GET /training/records/{name}` | [The record of a model](good-answer-fine-tuning-loop.md#the-record-of-a-model) as Markdown, also of a deleted training | admin, operator or auditor |
| `DELETE /training/examples/{key}` | Delete a file | admin |
