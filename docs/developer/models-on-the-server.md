# Models on the server

The models that a [cluster](rpc-clusters.md) and the server's own engine load are
files in `deploy/docker/dynamo-data/models` on the Coordinator's server. An
administrator looks after them on the screen: **Models on the server** in the
admin console, or in the Launcher under **Organisation**.

## On the screen

- **What is there:** each model with its size, who uses it, and whether it is the
  file that was checked for the catalogue.
- **Download** a model of the catalogue, the one that the Launcher offers for a
  computer too. The page says how large it is, its licence, and whether your GPU
  workers can hold it. **Pause**, **Go on** and **Cancel it** are beside the
  progress.
- **Delete** asks first. A model that a cluster or an engine of the server is set
  to can't be deleted.

Operators and auditors see the page without the buttons. Who asked for a model
and who deleted one is in the [record of changes](changes-and-audit.md).

Nothing is downloaded unless an administrator asks for it, in every
operational mode. The server asks only Hugging Face and,
when that fails, ModelScope, both over HTTPS.

## The speech model

The microphone of the chat sends recordings to a model on this server. An
administrator chooses it in the admin console, under **Voice & Speech**:

| Model | Languages | Size | Licence |
|---|---|---|---|
| Audar ASR V1 Flash, there at first | Arabic and English | 1.0 GB | AudarAI Open License v1.0 |
| Qwen3 ASR 0.6B | 30 languages | 1.0 GB | Apache-2.0 |
| Qwen3 ASR 1.7B | the same 30, with fewer mistakes | 2.5 GB | Apache-2.0 |

- **Use this one** downloads the model if it isn't here, and restarts the speech
  service with it. The present model goes on working until then, and the
  microphone rests for about a minute.
- If the speech service doesn't work with the new model, it gets the old one back,
  and the page says so.
- An installation or an update that is going on is finished first.
- **Test it** says which model the speech service runs. It asks the service itself.

The models are in `deploy/docker/speech-models.json`, each file with a fixed
version and SHA-256. The choice is in `.env` as `ASR_MODEL_FILE` and
`ASR_PROJECTOR_FILE`, so it stays after an update. For a model of your own that
llama.cpp can run, copy its two GGUF files into the folder, set both names there
and run `./scripts/nettrades start`. The page then says which file is in use.

To check a new entry of the list, send it the recording of the acceptance tests,
`tests/acceptance/data/recording.webm`. The test of the installed platform does so
with the model that is chosen.

## Without internet

Copy the GGUF file into the folder, with all its parts when it has several. It
appears on the page within a minute, and its SHA-256 is worked out while there is
nothing else to do. A file of the catalogue is recognised by its SHA-256.

## How it works

The Coordinator runs in a container that can only read the models.
`scripts/model-console.py` runs on the server once a minute
(`nettrades-model-console.timer`, or cron without systemd), tells the Coordinator
what is there, and takes at most one order with it. An order names a model of the
catalogue or a file in the folder, never an address or a place.

- A download is written to `.download` in the same folder and gets its name only
  when its SHA-256 is right. It never replaces a file.
- It goes on where it was after a pause, a lost line or a restart of the server.
- When both sites fail five times in a row without sending anything, it stops,
  the page says why, and the administrators get a notification.
- 5 GB of the disk always stay free, because the databases are there too.

To turn this off, run `sudo systemctl disable --now nettrades-model-console.timer`.
To see what the server reports, run `./scripts/model-console.py --show`.
`scripts/download-model.sh` still gets models by hand, also those that aren't GGUF
files.

## Routes

| Route | What it does | Role (signed in) |
|---|---|---|
| `GET /model-store` | The models on the server, the catalogue, the download, and what the last order did | admin, operator or auditor |
| `POST /model-store/orders` | An order for the server's next visit: `{"what": "get", "model": "<id in the catalogue>"}`, `{"what": "delete", "model": "<file>"}`, `{"what": "speech", "model": "<id in speech-models.json>"}`, or `pause`, `go_on`, `cancel`. `202`; `409` with the reason when it can't be done now | admin |
| `DELETE /model-store/orders` | Take back an order that the server hasn't come for | admin |

## Not built yet

Searching for other models here, and NODEs that get their models from this folder
([#617](https://github.com/nettrades/nettrades-platform/issues/617)).
