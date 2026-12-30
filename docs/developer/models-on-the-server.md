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
- **Other models:** search Hugging Face for a word, press **Show versions**, and
  download the one that fits. Beside each is its size, the licence, and whether
  your GPU workers can hold it. The first answer can take a minute, because the
  server comes once a minute; after that it stays for three minutes and answers
  within seconds.
- **Delete** asks first. A model that a cluster or an engine of the server is set
  to can't be deleted.

Operators and auditors see the page without the buttons. Who searched for
what, asked for a model or deleted one is in the [record of changes](changes-and-audit.md).

Nothing is downloaded or searched for unless an administrator asks for it, in
every operational mode. The server asks only Hugging Face and, when a download of
the catalogue fails, ModelScope, both over HTTPS. A search sends the words that
the administrator typed, and nothing about the organisation or its models.

NETTRADES has tried the models of the catalogue, and none of the others. A search
leaves out models that need an account on Hugging Face, and models in several
files. Both can be copied into the folder.

## Without internet

Copy the GGUF file into the folder, with all its parts when it has several. It
appears on the page within a minute, and its SHA-256 is worked out while there is
nothing else to do. A file of the catalogue is recognised by its SHA-256.

## How it works

The Coordinator runs in a container that can only read the models.
`scripts/model-console.py` runs on the server once a minute
(`nettrades-model-console.timer`, or cron without systemd), tells the Coordinator
what is there, and takes at most one order with it. An order names a model of the
catalogue, a file of a repository on Hugging Face or a file in the folder, never
an address, a checksum or a place.

- A file that was found is downloaded at the commit that its repository has at that
  moment, with the SHA-256 that Hugging Face says for it. A later change of the
  repository doesn't change a download that goes on.
- An answer to a search has 15 seconds and 2 MB at most, and is never fetched from
  another address.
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
| `POST /model-store/orders` | An order for the server's next visit: `{"what": "search", "words": "<up to 100 characters>"}`, `{"what": "files", "model": "<owner/name>"}`, `{"what": "get", "model": "<id in the catalogue>"}` or `"<owner/name/file.gguf>"`, `{"what": "delete", "model": "<file>"}`, or `pause`, `go_on`, `cancel`. `202`; `409` with the reason when it can't be done now | admin |
| `DELETE /model-store/orders` | Take back an order that the server hasn't come for | admin |

## Not built yet

NODEs that get their models from this folder
([#617](https://github.com/nettrades/nettrades-platform/issues/617)).
