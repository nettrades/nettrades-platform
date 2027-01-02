# NODE Architecture

## What the NODE is
A native desktop application that runs a private AI model on the user's own hardware. No Docker, no WSL, no repo clone. The user downloads an installer, runs it, and starts chatting—the same experience as LM Studio.

## What runs on the NODE
Three processes:
1. **`nettrades-node`** — the Go daemon. Ships in the installer.
2. **`llama-server`** — the inference engine. Ships in the installer.
3. **The Electron Launcher** — the GUI. Ships in the installer.

The Launcher spawns the daemon. The daemon spawns `llama-server`. None of them needs Python. The bundle has one file `python.zip`, which only runs [the code that a model writes](node-agent.md#code), in a sandbox.

A NODE can also be a **GPU worker**: it lends its GPUs to a model split
across computers by running `rpc-server` (ADR-024). The Go daemon runs that
role too (ADR-047, #181), so one daemon runs every NODE role: the engine
and the GPU worker. `scripts/install-node.sh` installs a GPU worker with
it (#322; [Installing a GPU worker](gpu-worker.md)).

**Without a screen** (#673) a NODE has no Launcher. `scripts/install-node.sh`
without options installs the same bundle as a service of the person who runs
it (`scripts/lib/node-alone.sh`), and `nettrades-node status`, `models`, `get`
and `ask` do at a terminal what the Launcher does on a screen
(`nettrades-node/terminal.go`; [how to use them](../user/getting-started.md#a-linux-computer-without-a-screen)).
They are clients of the daemon's local API, so the organisation's rules hold
for them too. On Linux they send the API token only to a daemon that the same
account, or root, has started. `get` offers the models of
`launcher/model-catalog.json` and recommends the same one as the Launcher: the
tests of both read `internal/catalog/testdata/choices.json`.

## Where a NODE connects

Every outbound connection a NODE makes, and what decides whether it is
made. The daemon's local API listens on `127.0.0.1` only; nothing on the
network can reach it.

| Connection | Made by | On its own | Enrolled | Model source `cache` |
|---|---|---|---|---|
| The Coordinator: enrolment, signed heartbeats, the policy (`internal/coordlink`) | daemon | never | always | always |
| WireGuard to the Coordinator (#181) | daemon | never | when the Coordinator gives it a tunnel | as enrolled |
| `huggingface.co`: model search, file lists, downloads (#308) | Launcher main process; the daemon downloads the URL the Launcher picked | when model search is on (Settings) | when the organisation's model source is `internet` (#310) and search is on | never |
| `www.modelscope.cn`: the other download site (#313) | Launcher main process, then the daemon | only for a download the person sends there, or the automatic retry they allowed | as on its own, within the model source | never |
| NETTRADES catalogue downloads | Launcher, then the daemon | yes | when the model source is `internet` or `catalogue` | never |
| Launcher updates: the GitHub release feed (ADR-041, #321) | Launcher | yes | yes, within the Coordinator's update policy | yes |

- **The HUB.** A NODE never connects to the HUB. Selling capacity and
  buying from the marketplace go through the organisation's Coordinator
  (ADR-037, #201); the NODE's selling check (`GET /v1/selling/eligibility`,
  #214) runs locally and sends nothing.
- **Inference.** Requests are answered by `llama-server` on the same
  computer. In the GPU worker role, `rpc-server` accepts connections only
  from the Coordinator's addresses (the worker firewall, #196, #233).
- **External AI APIs.** A NODE has none. External providers, where the
  operational mode allows them, are called by the Coordinator (ADR-045).
- **Every request goes to one named host**, over HTTPS, with no redirects
  to another host, a time limit and a size limit; a model file must match
  the SHA-256 pinned before the download starts.

## What the Go daemon does (and does not do)
**Go daemon:**
- Spawns and supervises `llama-server` (`os/exec`, context cancellation).
- Collects GPU/VRAM telemetry from the vendor tools (`nvidia-smi`, `rocm-smi`, sysfs, `system_profiler`), not NVML or IOKit bindings: see [GPU telemetry](#gpu-telemetry).
- Manages the WireGuard tunnel ([Windows and Linux](#wireguard)).
- Exposes `127.0.0.1:<port>` HTTP API for the Launcher.
- Registers as a systemd unit, Windows Service, or launchd plist.

**Go daemon does NOT:**
- Run the LangGraph supervisor.
- Talk to Odoo or any connector (ADR-043). Business systems are reached
  through the Coordinator's Connector Gateway, never from a NODE. The
  connections a NODE does make are listed in
  [Where a NODE connects](#where-a-node-connects).
- Serve the admin console.
- Run fine-tuning.
- **Do WSL port forwarding** (the NODE runs natively, no WSL).

## IPC between the Launcher and the daemon
The Launcher talks to the daemon over `127.0.0.1:<port>` HTTP, with a token generated on first run and stored in the OS keychain. Endpoints:
- `POST /v1/chat/completions` — OpenAI Chat Completions, forwarded to `llama-server`.
  A model thinks before it answers when its maker chose that, which its chat template says; a request changes it with
  `"chat_template_kwargs": {"enable_thinking": true}`. After 4,096 tokens of thinking the model has to answer
  (`"reasoning_budget_tokens"` sets another limit). `GET /v1/models` says `thinking: "on"` or `"off"` where it can be switched.
- `POST /v1/responses` — OpenAI Responses; `POST /v1/messages` and `POST /v1/messages/count_tokens` — Anthropic Messages (#184). Forwarded the same way; each format can be switched off.
- `GET /v1/policy`, `PUT /v1/policy` — the operational mode, the API formats and the model source in force, and the local settings (#184, #310).
  `PUT` takes a JSON Merge Patch (RFC 7396). A field left out keeps its value, `null` removes the local limit, and
  `api_formats` changes only the formats it names, for example `{"api_formats":{"responses":true}}`.
  On an enrolled NODE, a body that loosens the organisation's policy is refused with 409 and changes nothing (#324).
- `GET /v1/models` — list downloaded models, with each model's context length and tool support.
- `GET /v1/models/fit?model=NAME` — the memory check for a model, without loading it (#102; see "Memory check before a model loads").
- `GET /v1/model-settings/{name}`, `PUT /v1/model-settings/{name}` — what the person chose for one model (#296; see "Settings for each model").
- `POST /v1/models/download` — download a model. Refused (403) when the organisation's model source is `cache` (#310).
- `GET /v1/models/download` — every download with its progress and speed, and the space left on the models drive. `POST /v1/models/download/{id}/pause` and `/resume` stop and continue one; `DELETE /v1/models/download/{id}` stops it and deletes what has arrived (see "Downloads" below).
- `DELETE /v1/models/{name}` — delete a downloaded model. The loaded model is stopped first.
- `GET /v1/gpus` — GPU/VRAM telemetry.
- `GET /v1/keys`, `POST /v1/keys`, `DELETE /v1/keys/{id}` — application keys (#178): the Launcher creates, lists and revokes them.
- `GET /v1/selling/eligibility` — whether this computer can be sold on the marketplace, and every reason why not (read only; #214).
- `POST /v1/shutdown` — graceful shutdown of the daemon and `llama-server`.

The Launcher never runs `bash -c` and never interpolates user input into shell commands.

## Data
- SQLite in `node.db` in the data directory, WAL mode: [what the NODE saves](#what-the-node-saves-9).
- Models at `~/.nettrades/models/`.
- Binaries at `~/.nettrades/bin/`.
- Secrets in the OS keychain.

Planned (ADR-048): on shared computers, such as a computer room,
the service and the model store become machine-wide on every operating
system, and NODEs download models from their Coordinator's cache. A person's
chats belong to their signed-in account, not to the computer.

## OS service integration
- Linux: systemd unit `nettrades-node.service`.
- macOS: launchd plist `~/Library/LaunchAgents/ai.nettrades.node.plist`.
- Windows: Windows Service `NETTRADES Node`.

Installer registers the service. Uninstaller removes it.

## Model selection
- **A NODE on its own:** the person at the computer chooses, from the in-app catalogue.
- **A NODE with a Coordinator:** the person still chooses the model of the chat on this computer. For everything that goes through the Coordinator, the administrator's [rule](model-rules.md) counts.
- **A computer in an RPC cluster:** its graphics card works for the cluster's one model, which the administrator chooses for everyone ([RPC clusters](rpc-clusters.md)).

### Settings for each model

On the Models screen of the Launcher, under **Details** and **Settings**, a person can choose three things for a model (#296, `internal/modelset`):

| Setting | Without a choice | Argument of `llama-server` |
|---|---|---|
| `context_length`, from 4,096 to the model's own | As much as fits (`--fit`) | `--ctx-size` |
| `graphics_card`: `"off"` | As much of the model as fits | `--n-gpu-layers 0` |
| `temperature`, from 0 to 2 | As the model's maker chose | `--temp` |

- **The context is what counts for the memory.** Measured with a model of 0.6 GB on a processor: 8.1 GB of memory with its own context of 65,536 tokens, and 1.7 GB with 8,192.
- **Where they are:** in `node.db`, one row for each model. They go when the model is deleted.
- **For whom:** everybody who uses the model on this computer, other programs and the Coordinator too. Only the Launcher can change them, not an application key. A request that names its own temperature keeps it.
- **When:** from the next question on. The model is started again then, which ends an answer that is being written for somebody else, as a change to another model does.
- **The memory check** counts with them. `--fit` doesn't shorten a context that was chosen, so a model can be refused with it that loads without.
- **No number of layers.** `--fit` keeps the reserve on the graphics card free only while it may choose the number itself ([safety limits](node-host-safety.md)).
- `PUT` replaces all three; `null` and `""` go back to automatic. `GET /v1/models` names the context in force.

The reasons, and what vLLM, SGLang and NVIDIA Dynamo allow, are in [Who chooses the model](model-rules.md#who-chooses-the-model).

## Security
- Daemon binds only to `127.0.0.1` (never `0.0.0.0`).
- API token generated on first run, stored in OS keychain, never logged.
- WireGuard private key generated on the NODE, never leaves.
- Model downloads verified by checksum (SHA-256).
- Signed installer (see ADR-026).
- **Application keys** (ADR-044; #178): other applications on the
  computer, such as an editor, call the NODE with their own `ntk_` key,
  created and revoked in the Launcher and stored hashed. A key is required on
  every call. Serving to the local network is opt-in, and needs a key and
  TLS.
- **MCP host** (ADR-044): the NODE's chat can use local MCP servers
  that the person approves. It is off by default, and those servers are never
  reachable through the NODE's API.

## Host safety
A NODE runs on someone's computer, so it must never make that computer
unusable. The design is `node-host-safety.md` (PR #170; ADR-046).
- **Always on (merged, #176):** a GPU memory reserve through llama.cpp's
  `--fit` and `--fit-target` (more on a GPU that drives a display), small GPU
  batches on a display GPU, low CPU priority with cores left for the person,
  and a memory cap, with the engine stopped first when memory runs out.
- **Planned (#173 to #175):** the Shared, Available and Paused modes, quiet
  hours, and every setting adjustable in the Launcher, and on the
  Coordinator for an organisation. No record of anyone's activity is kept.

## What the NODE never needs
A person installs the NODE and chats with a local model without Docker, WSL,
Python, a terminal, an account or a Coordinator (ADR-025). It stays so whatever
is added to the platform: a feature that needs one of these belongs to the
Coordinator, or is an addition that a person chooses later.

Tests guard this on every pull request:
- `nettrades-node/easy_install_test.go` builds the program and starts it where no
  other program is found, without a keyboard. A model loads and answers (Linux
  and Windows). A second test reads the source for the names of programs that
  would have to be installed first.
- `launcher/test-e2e/first-start-requests.js` starts the Launcher the same way.

When one of them fails, change the new code and not the test.

## Joining a Coordinator
- **Merged (#167), Coordinator side:** an admin issues a single-use enrolment
  token. The NODE makes a key pair and signs its requests and heartbeats
  (ADR-034 decision 9).
- **Merged (#181), NODE side:** the daemon's enrolment client, with a join token.
- **Planned (ADR-048):**
  - the NODE finds its Coordinator by configuration, a DNS service record or
    mDNS;
  - the dashboard lists "found, not enrolled" computers;
  - NODEs are added by pairing code or by a fleet token for a whole room.

## Build and release
- `goreleaser` cross-compiles for `linux/amd64`, `linux/arm64` (Jetson), `darwin/arm64`, `windows/amd64`.
- Signed binaries published to GitHub Releases.
## Current implementation notes (issue #70, December 2026)

The sections above describe the target design. This section records what the
code in `nettrades-node/` and `launcher/` does **today**, so nobody relies
on a capability that does not exist yet. Where the two disagree, this section
is correct for the current code.

### Names and locations

| Item | Today |
|---|---|
| Daemon binary | `nettrades-node` (`.exe` on Windows). |
| Windows service | SCM name `NETTRADESNode`, display name "NETTRADES Node". |
| Installed binaries | `~/.local/share/nettrades-node/bin` (Linux), `~/Library/Application Support/NETTRADES/node/bin` (macOS), `%ProgramFiles%\NETTRADES\NODE` (Windows service). Not `~/.nettrades/bin`. |
| Models | `<data dir>/models`: `~/.local/share/nettrades-node/models`, `~/Library/Application Support/NETTRADES/node/models`, `%LOCALAPPDATA%\NETTRADES\node\models` (per user) or `C:\ProgramData\NETTRADES\node\models` (Windows service). |
| SQLite `node.db` | Built (#9): conversations, saved instructions and application keys. See [What the NODE saves](#what-the-node-saves-9). |
| API address | `127.0.0.1:47800` by default (`--addr`, loopback only; non-loopback is refused at startup). |

### API

`GET /health` (no token), `GET /v1/gpus`, `GET /v1/models`,
`GET|POST /v1/models/download`, `GET|DELETE /v1/models/download/{id}`,
`POST /v1/models/download/{id}/{pause,resume}`, `DELETE /v1/models/{name}`,
`GET /v1/models/fit`,
`POST /v1/chat/completions` (OpenAI Chat Completions, streamed through),
`POST /v1/responses` (OpenAI Responses), `POST /v1/messages` and
`POST /v1/messages/count_tokens` (Anthropic Messages), `GET|PUT /v1/policy`,
`POST /v1/shutdown`, `GET /v1/wireguard`, `POST /v1/wireguard/install`,
`POST /v1/wireguard/{start,stop,uninstall}`, `GET|POST /v1/keys`, `DELETE /v1/keys/{id}`,
`GET|PUT /v1/agent`, `GET /v1/agent/calls`, `GET /v1/agent/questions`, `POST /v1/agent/questions/{id}`, `GET /v1/agent/servers`, `PUT|DELETE /v1/agent/servers/{name}`, `POST …/check`, `POST …/approve`, `PUT …/use` ([the assistant's tools](node-agent.md)),
`GET|POST /v1/documents`, `POST /v1/documents/read`, `DELETE /v1/documents/{id}`, `GET …/passages/{number}`, `POST /v1/documents/search`, `POST|DELETE /v1/documents/meaning` ([documents](node-agent.md#documents)),
`GET /v1/selling/eligibility`
(`{"can_sell": false, "supported": false, "reasons": [{"code", "message",
"permanent"}]}`. By default a computer can't be sold. `supported` is false
for technology limits, such as Windows, macOS or a GPU that isn't NVIDIA,
and the Launcher greys selling out; a check that can't finish answers
`can_sell: false, supported: false`). Every `/v1` route needs
`Authorization: Bearer <token>`; requests with an `Origin` header or a
non-loopback `Host` are refused. The credential may also come in
`x-api-key`, as Anthropic's SDKs send it.

**Application keys (#178).** Applications on the computer, such as editors
and agent tools, use their own key (`ntk_` and 43 characters) instead of the
Launcher's token. A key works only on the inference routes (scope
`inference`: chat completions, responses, messages) and `GET /v1/models`
(scope `models:read`). The scope `agents` adds the NODE's
[own tools](node-agent.md) to the Responses format. On any other route, including `/v1/policy`, it gets
403. An unknown, revoked or expired key gets 401. The daemon stores
only each key's SHA-256 hash and last 4 characters, in its
[database](#what-the-node-saves-9). A new key is shown once, in the Launcher. If
the keys can't be read, they are switched off (never treated as empty),
and the Launcher's token still works.

### What the NODE saves (#9)

One SQLite file, `node.db`, in the daemon's data directory (mode 0600). SQLite
is part of the program ([modernc.org/sqlite](https://gitlab.com/cznic/sqlite), pure Go), so there is nothing to
install. `internal/store` opens it:

- **One daemon at a time.** The first one locks the file while it runs. A second
  one on the same data still answers with models, but without saved chats and
  application keys, and its log says why.
- **Tables** come from `internal/store/migrations/`, each in one transaction
  with its number (`PRAGMA user_version`). Migrations only add (ADR-041), so the
  version before still works with the file.
- **A database that can't be opened** is an error in the log, never replaced by an
  empty one.

**Conversations** (`internal/history`) are the Launcher's chats with the models
on this computer. Nothing sends them anywhere.

- Titles and messages are encrypted (AES-256-GCM). The key is in the keychain of
  the operating system, or in a 0600 file where there is none, and is made with
  the first conversation. When the keychain doesn't give it, the answer is 503
  with the reason, and the next request asks again. No new key is made
  as long as there are conversations. Deleting all of them works without the key.
  The same key encrypts [documents](node-agent.md#documents) and the settings of
  programs with tools, and stays the key for them.
- Deleting is real: SQLite overwrites the text (`secure_delete`), and its log is
  emptied before the daemon answers. Copies that a backup program made aren't
  reached; without the key they can't be read.
- **Who decides how long they are kept** (`internal/policy/chats.go`,
  `internal/history/rules.go`, #644):
  - On a NODE alone, the person: `chat_delete_days` in `PUT /v1/policy`, 0 is
    never. The daemon looks when it starts, every hour, and after a change.
  - In an organisation, its [rule](conversation-rules.md#chats-on-a-node),
    for chats that began while the computer belonged to it. The daemon keeps the
    rule, so it counts without a connection too. `chat_delete_days` is then 409.
  - Chats from before that, or from another organisation, stay the person's own
    (`own`). After the computer left, no rule of an organisation counts.
  - While the rule isn't known, nothing is removed; a chat only leaves the list.
  - An earlier message that is changed replaces what followed. Where the
    organisation keeps chats, what was replaced is kept as well, off the list.
  - When the clock jumps by more than 30 days, the daemon waits a day before it
    deletes anything.
- What the Coordinator's agent answered isn't saved on this computer.

```
GET    /v1/conversations?limit=&before=&id=   the last changed first; before and id are those of the last one known
GET    /v1/conversations/{id}                 one with its messages
PUT    /v1/conversations/{id}                 {"title", "from": 2, "messages": [...], "instructions": {"name", "text"}}: its messages from a place on
DELETE /v1/conversations/{id}                 204: for good; 200 {"kept": true}: off the list, kept for the organisation; 403: not allowed
DELETE /v1/conversations                      {"deleted", "kept", "refused"}: how many of each
```

They need the Launcher's token; an application key gets 403. Saving to a
conversation that was deleted is 404, so a late answer doesn't bring it back.

**Files with a question** (#296). `POST /v1/documents/read` gives the text of a
file, with its pages and headings, and keeps nothing. The same reader and limits
as for [the documents](node-agent.md#documents) are used, and in an organisation
the same rule says whether it is allowed. An application key gets 403.

- The Launcher puts the text behind the question, as `File: <name>`, and sends
  the whole conversation to the model each time. So it is saved with the
  question: a message has `"files": [{"name", "text"}]`, 50 at most.
- One question takes at most a million characters. What is more than the model
  can hold is refused by the engine, and the chat says what to do.
- **Pictures** (#933) go as `image_url` parts, at most 1,280 points wide and high,
  and are saved as `{"name", "picture": "data:image/…"}`. An address of a website
  is refused. A model that can't see gets their names.

**What a model needs to look at pictures** is a second file of its publisher, the
projector (`mmproj`). `launcher/model-catalog.json` names it for each model, pinned
like the model. It is downloaded when a person says so, and lies beside the model
as `mmproj-<file of the model>`. From the next request on the engine starts with it
(`--mmproj`), and `GET /v1/models` says `"vision": true`. It counts in the memory
check, is never listed or started as a model, and is deleted with it. Where an
organisation allows only chosen models, it has to be among them.

**Instructions** (`internal/preset`, #296) are what a person wants a model to be
told before it answers. They write them once and choose them in any chat.

- Names and texts are encrypted with the same key as the conversations.
- A chat has its own copy, which is saved with it. So it goes on as it began
  when the saved ones are changed or deleted. Where the organisation keeps
  chats, the copy for it has the instructions of that time.
- In `PUT /v1/conversations/{id}`, `instructions` left out stay as they are, and
  with an empty name and text there are none any more.
- At most 200 of them, each with a name of 80 and a text of 20,000 characters.
- The Launcher (`page/presets.js`) sends them as the first message, from
  `system`. For a chat with tools they become `instructions` of the request, and
  the NODE puts its own words about the tools behind them. They aren't sent to
  the Coordinator.

```
GET    /v1/presets        {"presets": [{"id", "name", "text", "changed_at"}]}
PUT    /v1/presets/{id}   {"name", "text"}; the caller makes the ID, a UUID, so a repeated request makes no second one
DELETE /v1/presets/{id}   204
```

These need the Launcher's token too.

### Token

64 hex characters from `crypto/rand`. Stored in the macOS Keychain, the
Linux Secret Service (`secret-tool`; install `libsecret-tools`), or Windows
DPAPI (`%LOCALAPPDATA%\NETTRADES\node-token.dpapi`). Without a keychain it
falls back to a 0600 file and the Launcher shows a warning. The Windows
service, which runs as LocalSystem, uses `C:\ProgramData\NETTRADES\node\token`
in a directory locked to SYSTEM, Administrators and the `--grant-user`
account. The locations are one contract shared by Go and the Launcher
(`nettrades-node/internal/secrets/testdata/contract.json`).

### GPU telemetry

Uses the vendor tools rather than NVML/IOKit bindings, so the daemon stays a
static, cgo-free binary: `nvidia-smi`, `rocm-smi --json`, sysfs for Intel,
`system_profiler` for Apple. Results are cached for 3 s, and each detection is
capped at 8 s. A value of `-1` means unknown (for example free VRAM on Apple
unified memory). The Launcher shows these readings before a load
(`launcher/vram-admission.js`, #28): it compares the model's size with the free
GPU memory, and says whether the model fits, fits with a smaller context, or
does not fit. Before a download it says how well a model runs on this computer
(`launcher/model-fit.js`), from what the computer has, not from what is free at
that moment. The daemon makes the final decision: it refuses a model that will
not fit, see
[Memory check before a model loads](#memory-check-before-a-model-loads-102).

**A card that isn't used (#934).** The engine falls back to the processor by
itself. So the NODE asks it once after the start which cards it can use
(`llama-server --list-devices`, with the rights that it has for a model). When
this computer has a card of its own and the engine finds none, `/health` has
`card_not_used`: a sentence for the person with what to do. The Launcher shows it
on Home, and `nettrades-node status` and the log have it too. In WSL this is the
usual case: NVIDIA's tools are there, and Vulkan for the card isn't.

The same model gives answers of the same quality on the processor, and much later.
So the NODE never changes the model by itself. What it recommends and what it says
about the speed of a model count such a card as none.

### Engine

One `llama-server` (pinned llama.cpp build, `launcher/node-runtime.lock.json`,
Vulkan on x64 Linux/Windows, Metal on Apple, CPU on Linux arm64) per NODE,
bound to `127.0.0.1` on a random port. The model is chosen per request; a
different model swaps the process. It waits until answers have ended first ([turns](#several-applications-at-once-296)).
A missing model is an error and is never substituted. With a GPU the engine
can use, layers are placed by `--fit` with the host-safety reserve as
`--fit-target`; with none, `-ngl 0` keeps every layer on the CPU
(`internal/hostsafety`). `--llama-arg` replaces these defaults.

### Downloads

A model is several gigabytes, so a download can stop and go on
(`internal/models`). `<name>.part` holds what has arrived, and
`<name>.part.json` what it belongs to: the SHA-256 of the whole file, its
address, its size, and how many bytes are certainly on the disk.

- **States.** `running` (with a `phase`: `connecting`, `checking`,
  `downloading` or `waiting`), `paused`, `done`, `failed`. `resumable` says
  whether `/resume` continues it.
- **A lost connection** isn't the end: the daemon waits (1 to 30 seconds) and
  asks for the rest with an HTTP range. After 8 attempts in a row that bring
  nothing new it stops, `failed` but `resumable`. An open connection on which
  nothing arrives for 60 seconds counts as lost.
- **When the daemon stops**, running downloads are saved, and listed as
  `paused` when it starts again. After a crash or a power cut at most the last
  256 MiB are fetched again.
- **The other site.** A new `POST /v1/models/download` with the same SHA-256
  goes on with what is here, also from another address.
- **The checksum** is always taken over the whole file: what is here is read
  again when a download continues. A wrong checksum deletes everything that
  arrived.
- **An unverified download** (`allow_unverified`) can't be paused, and nothing
  of it is kept when it ends early.
- **Space.** A download that would leave less than 1 GiB free on the drive is
  refused before it writes anything; `free_bytes` in the list is the space
  that is left (`-1`: not known).
- **An address with a query** isn't written to the disk, because the query can
  hold a token. After a restart, such a download goes on when it is started
  again.

### Several applications at once (#296)

The engine writes four answers beside each other and has one model at a time. It
doesn't know who asks, so `internal/turns` decides whose turn it is:

- **The person comes first.** Programs with an application key use three of the
  four places.
- **Programs take turns,** one request of each. One that sends a hundred doesn't
  keep the others waiting.
- **Another model waits** until the answers that are being written have ended.
  Requests for the model that is there go on for 30 seconds more; then the other
  has its turn.
- **When the person asks another model,** no program begins any more, and after 15
  seconds the person has it. An answer for a program that isn't ready by then ends.
- **A program has 32 requests that wait** at most. More get 429 with `Retry-After`,
  which the OpenAI and Anthropic libraries answer by trying again.

A request with the NODE's own tools keeps its place until its answer is complete,
also while the person is asked for a yes. Questions of the organisation (#611) have
rules of their own. Who waits is in no log and in no answer.

### Memory check before a model loads (#102)

Before the daemon starts or swaps `llama-server`, it checks that the model
fits the memory the engine may use (`internal/admission`, `memory_check.go`).
The Launcher's chat, and applications that call the API with their own keys,
get the same answer.

```
available = Σ over GPUs max(0, free VRAM − fit-target)
          + min(free system memory, host-safety allowance)
          + the memory of the model being swapped out
needed    = model file size + KV cache at 4096 tokens (--fit-ctx)
```

- **One reserve.** `--fit-target` is the GPU headroom and the host-safety
  allowance is the system-memory headroom; nothing else is added.
- **Swap is never counted.** A model that needs swap is too slow to use.
- **Unified memory** (Apple silicon) is counted once, as system memory.
  When the engine runs on the CPU only (`-ngl 0`), GPUs don't count.
- **The KV cache** is estimated from the GGUF metadata: layers, key/value
  heads and head size, at f16.
- **Answers:**
  - `fits`;
  - `shorter_context`: it loads, because `--fit` shortens the context, and
    the result says so;
  - `refused`: `409` with `"type": "insufficient_memory"` and the figures in
    `memory`;
  - `not_checked`: a figure couldn't be read, so the model loads. A
    telemetry failure never refuses.
- **Setting** `memory_check` in `PUT /v1/policy`:
  - `strict`: GPU memory only;
  - `balanced`: the default;
  - `off`.

  The Coordinator's NODE policy may set it too, and the stricter of the two
  is in force. A looser local choice is refused with 409.

The Launcher shows the daemon's answer in a model's **Details** on the Models
screen ("Right now"), and before it starts one (`launcher/vram-admission.js`,
source `daemon`). Its own size estimate is used only for catalogue entries
not downloaded yet, and when the daemon can't answer. **Allow models that may
not fit** in Settings sets `memory_check` to `off`, and clearing it sets it
back to the default. An organisation that requires the check refuses the
change.

### A model gives its memory back (#173)

`internal/giveback` stops the model that is loaded:

- **when no request has come** for `unload_after_minutes` (`PUT /v1/policy`):
  60 at first, 5 to 1440, 0 for never. A request that is on its way counts, so
  a long answer is never cut off by this.
- **when another program has taken the memory of a GPU:** less than 256 MiB is
  free in two looks, five seconds apart. Answers that are being written get 15
  seconds to end. A GPU that was full already when the model was loaded is left
  out. This isn't done with `--llama-arg`, where the operator chose how full
  the GPU gets, nor on a GPU worker.
- **after the computer slept,** when the model doesn't write one word within 30
  seconds, because some drivers lose what was on the GPU. Requests wait
  meanwhile. It is seen by the time between two looks, on every system.

The next request loads the model again, with the memory check above, and with
as many layers on the GPU as fit then. A request without `model` gets the one
that was stopped. A request that comes while a model is being stopped waits.
`/health` says why no model runs: `model_stopped` is `not_used`,
`memory_needed`, `paused`, `after_sleep` or `too_hot`. When a request came is in no log and no answer.

### The temperature limit (#173)

`temperature_limit` in `PUT /v1/policy` is 60 to 85 °C, 85 at first. The hottest
graphics card counts, whichever program made it hot
(`internal/giveback/heat.go`).

- **Above the limit** in two looks, five seconds apart, nobody gets a new
  answer: 503, why, and `Retry-After`. The person's own questions too, because
  they would heat the card as much as any other.
- **Answers that are being written may end.** After two minutes they have 15
  seconds more, and then the model is stopped. Else it stays loaded: a model that
  does nothing makes little heat.
- **It goes on by itself** when the card is 10 °C below the limit. A card that
  stops telling its temperature counts as cool after two looks.
- The Coordinator gives the computer no question meanwhile, and asks another.
- `/health` says `too_hot` with `degrees` and `limit`, while it lasts.
- The temperature is read only while a model is loaded, because asking a card
  wakes it up. Intel and Apple graphics don't tell it, so there is no limit there.
- A GPU worker isn't covered: a cluster's work doesn't come through the daemon.

### Pause (#173)

`paused_until` in `PUT /v1/policy` is a time (RFC 3339), `"resumed"` for a pause
that only the person ends, or null to go on. `/health` says it too. It is kept
when the NODE starts again, and no organisation can forbid it.

- The model is stopped within five seconds. Answers that are being written get
  15 seconds to end.
- Programs with an application key get 503, the end of the pause and
  `Retry-After`: they would start the model again.
- The person's own question in the Launcher is answered. The model starts for
  it, and stops a minute after the answer.
- Each heartbeat says `draining`, so the Coordinator sends no new work. The
  first one after the pause doesn't. It doesn't say why.
- A GPU worker keeps the memory that a running cluster has on it (`rpc-server`).
- [Reading documents by meaning](node-agent.md#documents-by-meaning) in the
  background waits. Questions about documents work.
- Downloads go on; they have a pause of their own.

### The computer stays awake (#173)

`internal/awake` asks the system not to go to sleep by itself while a request
is on its way or a model is being downloaded. `stay_awake` in `PUT /v1/policy`
turns it off; it is on at first. It never does this on battery, never for the
screen, and lets go as soon as the work ends or the daemon stops, however it
stops. `/health` says `keeps_awake`. Why it is done this way on each system is
in [Keeping the computer usable](node-host-safety.md#8-sleep).

#### Reduced rights (#190, #245, #246)

On Linux the daemon starts the engine with reduced rights, using Landlock,
which needs no privileges. The daemon starts itself again as the hidden
`sandbox-exec` command. That command confines itself and then replaces itself
with `llama-server`, so the engine is confined from its first instruction and
keeps the process ID that the supervisor and the host safety limits know
(`internal/sandbox`).

| The engine may | What |
|---|---|
| read | the models folder, its own folder, its run folder (the per-run API key), shared libraries, GPU driver files, and the parts of `/sys` and `/proc` that GPU and CPU detection read |
| read and write | `/dev/shm`, the GPU device nodes (`/dev/dri`, `/dev/kfd`, `/dev/nvidia*`, `/dev/dxg`), and its own threads (`/proc/self/task`): CUDA names the thread it starts, and finds no GPU when it can't |
| run | `llama-server` itself, and the dynamic loader |
| network | open plain TCP sockets only: no UDP, Multipath TCP or other Internet socket, and no io_uring (a seccomp filter); on Linux 6.7 and later, bind its own port only and make no outgoing connection (Landlock) |

Everything else is refused, including the person's home folder. Device
ioctls are not restricted, so the GPU drivers keep working.

**On macOS** the sandbox of macOS does the same (`seatbelt.go` has the rules).
The engine reads the same three folders and the system's libraries, binds its
own port on this computer, and makes no connection. Of the graphics card's
drivers and services it reaches those that Chromium allows its own graphics
process. `scripts/check-macos-engine.sh` checks on a Mac that the engine finds the
same graphics card as without the sandbox: if a rule were missing, it would only
be slow. Documents and the code that a model writes are confined the same way.

**On Windows** the engine gets a restricted token (`restricted_windows.go`). It
needs no administrator, and there is no `sandbox-exec` in between.

- **It may read** the same three folders, and what every user of the computer may
  read: Windows, its drivers, installed programs. Not the person's own files.
- **It may write** in one folder, `card-cache` beside `run`, and has no privileges. NVIDIA's
  driver keeps there what it builds for the card when a model is loaded. Its usual
  place belongs to the person, and their other programs load from it, so the engine
  doesn't get that one. Without a place of its own, loading took six seconds longer
  each time. Programs that the engine starts have the same rights.
- **The network isn't limited**: that would need an administrator. So the level is
  `partial`.
- **What changes on the disk:** each of the three folders gets one entry more in its
  access list, for a name that only the engine has. A folder on a disk without
  access rights (FAT, exFAT) can be read by everybody, the engine too.
- **Tried** on Windows 10 with an RTX 5070 Ti and a small model: the same speed as
  without reduced rights (about 460 tokens a second), and the same 0.7 seconds to
  load it from the second time on. Cards of AMD and Intel weren't tried.

`/health` reports the level as `engine_sandbox`:

| Level | Kernel |
|---|---|
| `full` | Landlock ABI 4 and later (Linux 6.7), with the socket filter; macOS: files and network |
| `partial` | ABI 1 to 3 (Linux 5.13 to 6.6, for example Ubuntu 22.04): files only. Windows |
| `unavailable` | no Landlock, or the system refuses what the daemon tried at its start |
| `off` | `--engine-sandbox off` |

The daemon starts at every level. Where the level is `full` or `partial`, a policy that
can't be applied stops the engine from starting: it never falls back to
running unconfined. `scripts/test-engine-sandbox-gpu.sh` shows on a GPU
computer that the confined engine still uses the GPU (NVIDIA or AMD).

### Model downloads

HTTPS only. A SHA-256 is required unless the request sets `allow_unverified`
(the Launcher must ask the user first). Connections to loopback, private,
link-local, CGNAT and reserved addresses are refused at dial time, for
redirects too. Environment proxies are not used. Partial files are removed on
failure.

### WireGuard

The daemon connects a NODE to its Coordinator over the internet on **Windows,
Linux and macOS**.

| | Windows | Linux | macOS |
|---|---|---|---|
| WireGuard | `wireguard.dll` and `tunnel.dll` in the package | in the kernel, version 5.6 or later | in the program (`wireguard-go`), on a `utun` interface |
| Runs as | a service of its own | `nettrades-wireguard.service`, whose only right is `CAP_NET_ADMIN` | the LaunchDaemon `ai.nettrades.wireguard`. It makes the interface as root, and goes on as `nobody` |
| Set up through | the API, when the daemon runs as the service | `nettrades-node wireguard`, or the API when the daemon is root | as on Linux |
| Private key | given with the configuration | made on the NODE; a configuration that has one is accepted too | as on Linux |

On Linux and macOS:

```bash
sudo nettrades-node wireguard key                          # the public key, for the administrator
sudo nettrades-node wireguard install --config-file FILE   # connect, now and at every start
nettrades-node wireguard status                            # how the connection is
sudo nettrades-node wireguard stop                         # until the next start of the computer
sudo nettrades-node wireguard uninstall                    # remove it, and the key
```

- **The file** has the usual wg-quick format, with one `[Peer]`, and only its
  owner may read it (`chmod 600`). Only settings of the connection are
  accepted; commands such as `PostUp` are refused.
- **What goes through it** is the Coordinator's private network in
  `AllowedIPs`, nothing else. A file with `0.0.0.0/0` is refused, and so is a
  network this computer already has a route to. A `DNS` line isn't used.
- **When there is no answer**, the Coordinator's name is looked up again every
  30 seconds, so it may move to another address.
- **There is no replacement.** On a Linux kernel without WireGuard the installation
  stops and says so. Nothing connects without encryption.
- **Files:** the key and the configuration are in `/etc/nettrades/wireguard`,
  for root only. The service runs its own copy of the program in
  `/opt/nettrades/wireguard`, because a person's NODE is in a folder that the
  person can change. On macOS the
  key and the configuration are in `/Library/Application Support/NETTRADES/wireguard`,
  and the program in `/Library/PrivilegedHelperTools/ai.nettrades.wireguard`.
- **A NODE that isn't root** (the usual one) shows the status. To change the
  connection, its API answers 403 with the command to run.

### Service install and update

In the Launcher, **Settings, General, Work while the Launcher is closed** (or
`nettrades-node install`) copies
the bundle to the stable location above and registers:

- **Linux:** a systemd **user** unit. It stops at logout unless
  `loginctl enable-linger <user>` is set.
- **macOS:** a LaunchAgent (runs while logged in). It belongs to the Launcher
  (`AssociatedBundleIdentifiers`), in whose name macOS asks for the local network.
- **Windows:** a service (one UAC prompt).

Re-running install updates in place: it stops the service, swaps the
directory and restarts. The Launcher offers "Update service" when the
installed version differs from the bundled one. The Windows installer also
removes the old WSL `portproxy` and firewall rules.

### Joining a Coordinator, and the GPU worker role (#181)

**Enrolment.** An administrator makes a one-time token on the Coordinator
(`POST /nodes/enrolment-tokens`). The answer includes a **join token**,
`nte2.<token>.<authority>`, which also carries the Coordinator's NODE
certificate authority (its certificate, about 550 characters) (#192). The
answer also gives `ca_pin`, the authority's fingerprint. On the NODE:

```bash
nettrades-node enrol --coordinator https://10.44.0.1:8443 < join-token.txt
```

**On a Mac** (#101). In one building no WireGuard is needed. macOS asks the
person before NETTRADES may connect to computers in the same network; the words
are in `launcher/package.json` (`NSLocalNetworkUsageDescription`). Without a yes
the heartbeats fail, and `last_error` says where to turn it on: System Settings,
Privacy & Security, Local Network. `enrol` in a terminal works without it,
because macOS never asks for programs that run there.

The token is read from standard input (or `--token-file`), never from the
command line, where other users could see it in the process list. The
NODE makes an Ed25519 key pair on first use and keeps the private key in the
same store as the API token (a 0600 file, or DPAPI on Windows). It sends only
the public key. The Coordinator answers with the NODE's key (`nd-…`) and the
address it recorded, saved in `<data dir>/coordinator.json`. `--force`
enrols again, for example after the identity was lost.

**Managing tokens (#337).** On a Coordinator, the Launcher's screen
**Computers, Add a computer** makes these tokens (`launcher/enrolment-tokens.js`). You choose the role
(GPU worker or inference NODE) and how long the token can be used (1 hour,
24 hours or 7 days). The main process calls the Coordinator with the service
key, so the page never sees the key. The new token is shown once, with the
`ca_pin` fingerprint. **Save to a file** writes it to a new file that only you
can read (0600), and never overwrites a file. The page asks for the file by
the token's id, so the token is never sent back from the page, and it is
never logged. Closing the window forgets the token.

The screen lists the open tokens, or every token with their state (`open`,
`used`, `expired`, `revoked`) through `GET /nodes/enrolment-tokens`. It
never shows the token itself, which the Coordinator stores only as a hash.
An open token can be revoked (`POST /nodes/enrolment-tokens/{id}/revoke`).
Enrolment then refuses it, as it refuses a used or expired token.
A NODE that has already joined is revoked with `POST /nodes/{node_key}/revoke`.

**TLS with the Coordinator's own authority (#192).** The Coordinator serves
NODE traffic on its own TLS listener (port 8443 on `HUB_BIND_IP`), with a
certificate from a private NODE certificate authority that only the
Coordinator holds (`src/core/node_tls.py`, made by
`scripts/init-node-tls.sh`). It is not a public authority: NODEs connect on
private and WireGuard addresses, which public authorities don't certify, and
a public certificate's key changes at every renewal. On every connection,
enrolment included, the NODE runs the standard certificate check with the
authority from the join token as its only trusted root, for the address it
dialled. The operating system's trusted authorities play no part, so a
certificate from any public authority, or a proxy that intercepts TLS, is
refused before the token is sent.

- The certificate always names `127.0.0.1` and `localhost`, so a NODE on the
  Coordinator's own computer enrols the same way, at `https://127.0.0.1:8443`.
- The authority is saved in `coordinator.json` and used for every
  heartbeat. `enrol` prints its fingerprint (`ca_pin`); it must match the
  `ca_pin` the Coordinator showed with the token.
- Renewing the Coordinator's server certificate (run
  `scripts/init-node-tls.sh` again; it lasts 397 days) keeps the authority,
  so enrolled NODEs need nothing. A new authority means enrolling every
  NODE again.
- **One installation is in force (#669).** A Coordinator that moves to another
  computer takes its authority with it, so two computers can have it. The
  server certificate therefore carries a number that the authority signed: the
  second in which this installation took over. The NODE keeps the highest
  number that it has seen (`in_force` in `coordinator.json`). It refuses a
  lower one while it connects, sends nothing there, and says so in
  `last_error`. Renewing keeps the number. `scripts/init-node-tls.sh
  --take-over` raises it, and `restore.sh --recovery-kit` does that by itself.
- The authority's private key is in `deploy/docker/secrets/node-tls-ca/`.
  No service mounts it: only `scripts/init-node-tls.sh` does, while it
  issues a certificate. The running Coordinator has the server certificate
  and key and the authority's certificate only. Keep a copy of the key
  offline; to renew, it must be back in that folder.
- The link uses TLS 1.3 only, on both ends.
- The Coordinator address must use `https`. Plain `http` is accepted only
  for this computer (loopback), and the Coordinator refuses enrolment and
  signed heartbeats on its plain port from anywhere else. Addresses with a
  user name, a path, a query or a link-local host are refused.
- The NODE never uses a proxy from the environment for this traffic and
  never follows redirects.
- Only `/nodes/enrol`, `/nodes/heartbeat`, `/nodes/models`,
  `/nodes/models/file`, `/nodes/work`, `/nodes/work/answer` and `/health` are served on the NODE listener; the
  administrator API answers 404 there.
- The worker traffic itself (llama.cpp's RPC protocol, Coordinator to
  `rpc-server`) has no TLS of its own; it runs inside WireGuard (ADR-047).

The Launcher also accepts only `https` for any server address that is not
this computer.

**Heartbeats.** Once enrolled, the daemon sends `POST /nodes/heartbeat`
every 10 seconds. Each one carries a token signed with the NODE's key that is
valid for at most 60 seconds, names the Coordinator, has a unique ID, and
holds a SHA-256 of the exact body. A token copied from one heartbeat cannot be
replayed or attached to a different body. The NODE and the Coordinator check
against the same test vector
(`internal/coordlink/testdata/heartbeat_vector.json`, and
`src/core/tests/test_node_enrolment_go_vector.py`).

**Models from the Coordinator (#617, ADR-048 decision 5).** An enrolled NODE
can get its models from the Coordinator, so an organisation downloads each
one from the internet once. Both requests are signed like a heartbeat
(`src/core/node_models.py`):

| Request | Body | Answer |
|---|---|---|
| `POST /nodes/models` | `{}` | The models: `sha256`, `filename`, `name`, `quant`, `licence`, `size_bytes` |
| `POST /nodes/models/file` | `{"sha256", "start"}` | The file from the byte `start` on: 200, or 206 with `Content-Range` |

- A model is offered when it is one file, a language model, and the server has
  worked out its SHA-256 (the page **Models on the server**). The rule for
  people's own models (`own_models`) counts here too.
- A NODE names a model by its SHA-256, never by a file or a folder.
- One process of the Coordinator serves 64 downloads at the same time, and two
  of one NODE. The others get 503 with `Retry-After`.

**The operational mode follows the Coordinator (#185, ADR-045).** Each
heartbeat answer carries the Coordinator's operational mode,
`{"policy": {"operational_mode": "sovereign" | "hybrid" | "cloud"}}`. The
NODE follows it:
- Before the first answer, and for a mode it can't read, it uses 100%
  Sovereign AI.
- A looser mode (Hybrid Mode or Cloud) lapses to 100% Sovereign AI after
  15 minutes without a fresh answer, so a change to a stricter mode can't be
  missed for long. 100% Sovereign AI never lapses.
- A NODE that isn't enrolled starts in 100% Sovereign AI. The person at the
  computer can choose another mode.

**The three buttons (#428).** One panel (`launcher/mode-switch.js`) shows
the modes in the Launcher and in the Coordinator's admin console, whose image
holds a copy of it:

| Where | Whose mode | How it is stored |
|---|---|---|
| Launcher, Home and Organisation, on a computer that administers a Coordinator | the organisation's | `PUT /operational-mode` with the service key |
| Launcher, Settings (Privacy), and Home on any other computer | this computer's | `PUT /v1/policy` of the NODE |
| Admin console, Operational mode | the organisation's | `PUT /operational-mode` as the person who is signed in |

- A stricter mode is one press. Before a looser one, the panel says what may
  leave, where to, and what is connected now. The Launcher asks this in its
  main process (`launcher/mode-control.js`), so a script in the page can't
  skip it.
- `previous_mode` names the mode the change was decided on. When somebody else
  changed it in the meantime, the Coordinator answers 409 with the mode in
  force and changes nothing.
- The header `X-NETTRADES-On-Behalf-Of` names the person who pressed the
  button. Only the service key may send it, and the audit log keeps it.
- What can't be read is shown as an error, never as a mode.

**API formats and "stricter wins" (#184, ADR-045).** Applications built for
the OpenAI or Anthropic APIs use the NODE's own models by changing only the
base URL and the key. The NODE serves three request formats from its local
models: OpenAI Chat Completions, OpenAI Responses and Anthropic Messages.
Nothing is sent to OpenAI, Anthropic or any other outside service; the
daemon forwards inference only to the local engine on a loopback address.

Each format can be switched on or off. Chat Completions is on by default;
Responses and Messages are off until someone switches them on. A format
that is off answers 404.

Two sources decide what is in force (`internal/policy`):
- the local settings, which the person changes in the Launcher
  (`settings.json` in the data directory);
- for an enrolled NODE, the Coordinator's policy, which each heartbeat
  answer carries:
  `{"policy": {"operational_mode", "api_formats": {"chat_completions",
  "responses", "messages"}, "mode_lapse_seconds", "model_source",
  "own_models", "agent_tools", "agent_changes", "agent_servers",
  "chats"}}`.
  The administrator sets it under **Nodes** in the admin console, or under
  **Organisation, Rules for computers** in the Launcher (`launcher/nodes-admin.js`).
  Both use `PUT /node-policy` (migrations 0005, 0010, 0046 and 0057 to 0059),
  and `chats` with the [rules for conversations](conversation-rules.md#chats-on-a-node).
  The NODE keeps the last one it received in `coordinator-policy.json`, so
  it still applies after a restart without contact. A stored policy that
  can't be read counts as every format off, models from the cache only and
  none that may run.

  `agent_tools` says whether a model on the NODE may list, read and search
  the folders that the person there chose (#645). It is `false` until an
  administrator allows it. `agent_changes` says whether it may also propose
  changes to text files there; each one is made only after the person said yes
  to it. It is `false` at first too, and counts only with `agent_tools`.
  `agent_servers` lists the programs with tools (MCP servers) that people may
  add there (#646): at most 20, each `{"command", "args"}`, and a program with
  any other argument isn't in it. It is empty at first, which means none. A NODE
  that no organisation runs has no such rules.

Stricter wins:
- a format is served only if both allow it;
- the mode in force is the stricter of the two;
- a local value looser than the organisation's is refused (409, "set by
  your organisation");
- an unset local value follows the organisation.

A looser mode lapses after `mode_lapse_seconds` (15 minutes by default)
without an answer. The formats keep the last policy, so local models carry
on serving. A stricter policy applies from the next request.

The Launcher shows the formats under **Connect apps**
(`launcher/policy-view.js`). For an enrolled NODE, what the organisation
switched off is greyed out with "Set by your organisation".

### Computers that answer for the organisation (#611)

A NODE can answer questions of other people in the organisation with the model
that it has loaded. To the [AI Router](ai-router.md) all these computers
together are one engine, "Computers".

**Who decides.** Both have to agree:

- An administrator turns it on for each computer, under *Nodes*
  (`PUT /nodes/{node_key}/answers`, with a recent sign-in; it is in the record
  of changes). It is off at first.
- The person at the computer can refuse in the Launcher under *Settings,
  Models* (`answer_others` in `PUT /v1/policy`). It is on at first, and does
  nothing until the administrator has turned it on.

**The person at the computer comes first.** It takes no question while they use
the model or have paused it, and one at a time while somebody is at the computer
([several when nobody is](#several-people-at-the-same-time-944)). The NODE never changes the model
that they loaded, and loads one for others only when an administrator named it
([below](#a-model-that-is-kept-ready-939)). A question of
others counts as a use, so the model isn't stopped
[for lack of use](#a-model-gives-its-memory-back-173) while it is asked. After
it was stopped, the computer answers again when its person loads a model. For a
computer that should always answer, choose *Never* there. A GPU worker answers
none: its memory belongs to the cluster.

**Which model.** One that is in the Coordinator's folder, known by its SHA-256.
People choose it by the same name as everywhere else, and never see which
computer answered.

**How it works** (`internal/answering`, `internal/coordlink/work.go`,
`src/core/node_work.py`). No port is opened on the computer:

1. The NODE sends `POST /nodes/work` with the SHA-256 of its model, signed like
   a heartbeat. The Coordinator keeps the request open until there is a
   question, or answers 204 after a while.
2. The NODE asks its own engine and sends the answer back in the body of
   `POST /nodes/work/answer` while it is written.
3. When the person who asked goes away, or the administrator turns the computer
   off, the engine is stopped at once.

Until the first piece of an answer has come, another computer is asked when one
goes away. After that, another computer with the same model writes the rest (next
section).

`/health` says `answers_others`: how many questions were answered since the
start, how many are being answered now (`now`), and `state`:

| `state` | |
|---|---|
| `off` | The administrator hasn't turned it on |
| `refused` | The person at the computer doesn't want it |
| `no_model` | No model is loaded |
| `not_ours` | The model that is loaded isn't in the Coordinator's folder |
| `busy` | The person uses the model, or has paused it |
| `waiting` | Ready for a question |
| `answering` | Answering one, or several |
| `no_contact` | The Coordinator can't be reached |

#### Several people at the same time (#944)

A computer with a graphics card that nobody sits at answers up to four questions
beside each other, at most as many as its engine has places.

- **Is somebody there?** (`internal/presence`) Signed in at the computer's own
  screen, and not locked: logind on Linux, the console session on Windows. Who
  touched neither keyboard nor mouse for `away_after_minutes` (`PUT /v1/policy`: 5
  to 120, 15 at first) counts as gone, unless a program keeps the screen on. What
  can't be read counts as somebody, and so do macOS and WSL. It is asked every two
  seconds at most while answers are being written, is used for that one decision,
  and is in no log, no file and no message.
- **The time without keyboard and mouse:** on Linux the desktop tells logind. One
  that doesn't looks used. Windows shows it only to a program at that screen, so the
  Launcher reports it (`PUT /v1/idle`, `launcher/main/idle.js`): after a minute
  without a touch, every ten seconds, and once when the person is back. The NODE
  takes it only from a program in the session at the computer's own screen, keeps the
  last one in memory for 25 seconds, and shows it nowhere.
- **Somebody comes back:** what is being written goes on to its end. After that it
  is one at a time.
- **The person, or a program on this computer, asks the model:** nothing of others
  begins. A question that comes in the same moment is given back, for another
  computer.
- **Room.** All answers share the engine's context, and a full context ends all of
  them. So another question begins only when it fits beside the others
  (`internal/answering/room.go`): its own length, and the limit of its answer, or a
  quarter of the context when it names none (4,096 tokens at least). It waits for 20
  seconds for that, and then another computer is asked. With a small context it is
  one at a time by itself.
- **Shared out evenly.** A computer has one offer open at a time. It opens the next
  one when a question has its place, and says in the header `X-NETTRADES-Busy` how
  many answers it writes. The Coordinator asks the one with the fewest, so each
  person has a computer for themselves as long as there are enough.

Measured with the pinned engine on a processor and a small model: four short
questions took 2.1 seconds together instead of 7.6 one after the other. Four
conversations of 900 words in a context of 2,816 tokens came one after the other,
and all four were answered whole; begun together without the rule above, all of them
had ended with an error.

#### Which computer gets a question (#954)

1. One that writes fewer answers than the others.
2. Of those, the one that wrote the last answer of this conversation. Its engine still
   has the conversation in its memory. Another one would have to read all of it again.
3. Otherwise the one that has waited longest.

A computer that went in the middle of an answer, or got a question and didn't begin,
comes after all others for a minute, whatever it says itself. One that says itself
that it can't just now doesn't count as that.

Measured on a processor with a small model and a conversation of about 780 tokens: the
first word came after 0.5 seconds on the same computer, and after 4.5 seconds on
another one. Choosing looks at one computer, also among 2,000. Each replica of the
Coordinator remembers this for itself, for an hour, as a number without any text.

#### A computer goes in the middle of an answer (#949)

It is switched off, loses the network, or its person needs the model. Then another
computer with the same model file goes on (`src/core/going_on.py`). It gets the same
question and, behind it, what is written so far as the beginning of the assistant's
message; llama.cpp writes only what is new. The caller sees one answer, with one ID
and the tokens of both parts.

- **Up to twice for one answer.** If other computers have the model but are busy, a
  free one is waited for as for a new question. If there is no other one, the caller
  is told after two seconds, and what was written stays.
- **Not joined:** a tool that is being called, an answer that has to follow a schema
  or a grammar, several answers at once, and the probabilities of tokens.
- **An answer that isn't streamed** begins again from the start, because nobody has
  seen anything of it.
- A computer that says nothing counts as gone after 15 seconds; one that is switched
  off properly, at once.
- This is for the computers that answer whole questions. An answer of a cluster, or of
  a registered engine, still ends with a message.

Measured with two real engines (b13047, a model with 0.6 billion parameters, on a
processor): cut in the middle of a thought, at its end and in the text, no gap, no
word twice, and a pause of 0.2 seconds at most. With a long conversation the pause is
longer, because the second computer has to read it first.

#### A model that is kept ready (#939)

An administrator can name the model that such a computer keeps ready with nobody at
it (`model`, a SHA-256, in `PUT /nodes/{node_key}/answers`). Only then can one
computer take over when another is switched off.

- **The NODE** (`internal/standby`) hears of it in the answer to its heartbeat
  (`keeps_model`). While no model is loaded it loads that one, and gets the file
  from the Coordinator first if it has none. It isn't stopped for lack of use.
- **The person comes first.** A model that they loaded stays. After a model went
  away, for example because a game needed the memory, the NODE waits ten minutes.
  In a pause it does nothing. Refusing to answer for others ends this too.
- **After a failure** it waits one minute, then longer, half an hour at most.
- **Where it is seen:** each heartbeat says how it stands (`standby`), a change at
  once; `GET /nodes` and the page *Nodes* show it, and name a model that only one
  computer keeps ready. On the computer, `/health` has `keeps_ready`.

| `standby` | |
|---|---|
| `ready` | The model is loaded |
| `other` | The person has loaded another one |
| `waiting` | For the person, or until the ten minutes are over |
| `downloading`, `loading` | On its way |
| `no_room` | Not enough free memory |
| `failed` | The log of the NODE says why |

**Privacy.** The connection is encrypted, and the NODE keeps neither question
nor answer, on disk or in a log. But they are in the memory of that computer,
so **whoever manages it could read them.** That's why it is chosen for each
computer, and the screen says it first.

**Size.** Each replica of the Coordinator uses the computers that wait at it,
and keeps nothing about them elsewhere, so replicas can be added. A test has
2,000 computers waiting at one replica answer 2,000 questions and must end
within 10 seconds (`src/core/tests/test_node_work.py`).

### Which models may run (#616)

On a NODE alone the person chooses. `own_models` is the organisation's choice for its enrolled NODEs:

| `choice` | `models` | What may run |
|---|---|---|
| `any` (the default) | empty | Any model |
| `listed` | `[{"name", "sha256"}, …]`, at most 200 | Only these; an empty list means none |
| `fixed` | exactly one | Only this one |

- **A model is known by the SHA-256 of its file.** The name is for people to read, so a file with another name is the same model, and another file with this name is not.
- **The daemon checks it** before every request that would use a model, whoever asks: the Launcher, an application with a key, or a program with the daemon's token. The answer is 403 with the code `model_not_allowed`, and names what is allowed. A download that would end in such a model is refused too.
- **A new rule also stops a model that runs already**, within seconds of the heartbeat that brings it.
- **It counts without a connection.** Before the Coordinator's first answer, and while the stored rule can't be read, no model runs.
- **The Launcher shows it:** the rule in words, only the downloads that are allowed, and *Not allowed* beside a model that is here but may not run.
- `GET /v1/models` says for each model whether it is `allowed`, once its file has been read. A file is read again only when it changes. Without a rule no file is read.

### Where models come from (#310, ADR-048 decision 5)

`model_source` is the organisation's choice for its enrolled NODEs:

| Value | The NODE may get models from |
|---|---|
| `internet` | Hugging Face search, an address the person types, and the NETTRADES catalogue |
| `catalogue` (the default) | the NETTRADES catalogue only: known sources and pinned checksums |
| `cache` | the Coordinator's model cache only: nothing from the internet, for sites without internet access |

- **A NODE on its own** uses `internet`.
- **An enrolled NODE** uses its Coordinator's value. Some answers count as `cache`, the strictest:
  - an unknown value;
  - a stored policy that can't be read;
  - no answer from the Coordinator yet.
- **A Coordinator from before #310** sends no value. Its NODEs use `catalogue`, the Coordinator's default.

The rule is enforced twice:
- **The Launcher** (`launcher/model-source.js`) asks the daemon's policy before each download. It refuses what the source doesn't allow, with the organisation's rule as the message. The Models screen hides those download buttons and shows "Set by your organisation".
  Hugging Face model search (#308) is `internet` too: its search, file list and download each ask first, so under `catalogue` or `cache` nothing is sent to Hugging Face and the search box shows the organisation's rule instead of results.
- **The daemon** gets nothing from the internet under `cache`, whoever asks. A download goes to the Coordinator then; without a link to one, or without a SHA-256, it is refused (403).

**The Coordinator comes first (#617).** An enrolled NODE asks its Coordinator before any site, under every one of the three (`internal/models/source.go`):
- The place is chosen again for each attempt: the Coordinator when it has the model, otherwise the site, if the organisation allows it. So a download can begin at one place and go on at another. The SHA-256 of the whole file decides.
- When the Coordinator serves many computers at once, the NODE waits for its turn. That doesn't count as a failed attempt.
- `GET /v1/models/coordinator` lists what the Coordinator has. `POST /v1/models/download` with `{"coordinator": true, "filename", "sha256"}` gets one from there only.
- The Models screen shows these models with the others (`launcher/coordinator-models.js`): one more place for a model of our catalogue, and an entry for any other.

`GET /v1/models` adds each model's context length and tool support, read
from the GGUF metadata (`internal/gguf`), so editors can choose which models
agent mode may use. `capabilities.vision` stays false until the engine loads
a vision projector.

**Worker role.** On a computer set aside for a Coordinator, the daemon
also runs llama.cpp's `rpc-server`, which the Coordinator uses to spread one
model over several computers (ADR-047). This replaces the Python agent.
On a dedicated Linux computer, `scripts/install-node.sh` installs the daemon
and `rpc-server`, enrols the computer and runs the daemon as the system
service `nettrades-node` ([Installing a GPU worker](gpu-worker.md)). By
hand, for a computer someone signs in to, `install` writes a per-user
service:

```bash
nettrades-node install --role worker --rpc-host 10.8.0.2
```

- One `rpc-server` per graphics card, each with its card's name (`-d`, for
  example `Vulkan0` or `CUDA0`), on ports from `--rpc-port` (default 50052) upwards. With no GPU, one CPU process.
- `rpc-server` has no authentication, so it listens on **one** IP address:
  the WireGuard or LAN address given in `--rpc-host`. Every-interface
  addresses, host names and public addresses are refused: over the
  internet a worker is reached only through WireGuard, on its WireGuard
  address.
- **Firewall (#196).** The worker does not start `rpc-server` until a
  firewall rule admits only the Coordinator to its ports. On Linux this is
  an nftables table of its own, `inet nettrades_rpc`, which runs just before
  the usual filter chains. It accepts the Coordinator's address and drops
  everyone else on the `rpc-server` ports. It never opens anything another
  firewall closes, and changes nothing for other ports. Once, as root:

  ```bash
  sudo nettrades-node firewall apply --allow 10.44.0.1 --persist
  ```

  `--persist` saves the rule in `/etc/nettrades/rpc-firewall.nft`, with the
  `nettrades-rpc-firewall.service` unit that loads it at boot and the
  `nettrades-rpc-firewall-keep.timer` that loads it again every minute
  (#233). Loading it is one nftables transaction, so a rule that is already
  there is left as it is.
  `firewall show --allow …` prints the rule for administrators who manage
  the firewall another way; `firewall remove` takes it all away, stopping
  the timer first. The
  Coordinator's address comes from `--rpc-allow`, or from the enrolment
  when the Coordinator was enrolled by IP address. Ports 50052 to 50059 are
  covered by default (`--count`), one per GPU. Windows and macOS have no
  rule yet, so the worker role runs on Linux only.
- **While `rpc-server` runs (#233),** the worker checks the rule again every
  30 seconds. As root it checks the loaded table and, if the rule differs,
  loads it once more. Otherwise it checks the saved rule, the boot unit
  and the timer. If the check still fails, every `rpc-server` stops, the
  heartbeat stops offering them, and `GET /health` (`worker_firewall`) and
  the log say why. Restore the rule and restart the service to start them
  again.
- **Stopping (#322).** On a stop (SIGTERM, Ctrl+C or `POST /v1/shutdown`)
  an enrolled worker first *drains* (`nettrades-node/drain.go`): it waits
  for the heartbeat loop to end, sends one heartbeat marked `draining`, so
  the Coordinator marks it unavailable and sends it no new work, and keeps
  `rpc-server` running for `--drain-seconds` (default 30, at most 40) so
  work already on it can finish. The firewall check goes on meanwhile.
  There is no wait if `rpc-server` has already been stopped, if no
  Coordinator is enrolled, or under the Windows service manager, whose
  preshutdown window has no room for it. The service units allow 90 seconds
  for the stop (systemd `TimeoutStopSec=90`, launchd `ExitTimeOut` 90).
- The memory reported to the Coordinator is the GPU memory minus the host
  safety reserve. No `--mem` flag is passed, because its meaning differs
  between llama.cpp builds.
- When the daemon runs as root (Linux), `rpc-server` runs under its own
  account, `--rpc-account` (default `nettrades-rpc`), with the video and
  render groups. If that account is missing, `rpc-server` is not started.
  Under the per-user service it runs as that user.
- `rpc-server` is in the NODE bundle for Windows, macOS and Linux on x64,
  next to `llama-server` and of the same release. `--rpc-bin` names another
  one, which must be the same release of llama.cpp as the Coordinator's engine
  ([RPC fabric](rpc-fabric.md#the-same-release-everywhere)).
- The daemon asks `rpc-server` which graphics cards it can use, and starts
  one process for each (`internal/worker/devices.go`). A card that a build
  offers twice, through CUDA and through Vulkan, counts once. A worker with an
  NVIDIA or AMD card that `rpc-server` can't use does not start, and says why.
- For an `rpc-server` compiled with ROCm: AMD cards that need
  `HSA_OVERRIDE_GFX_VERSION` take it from the service's environment.
- `install` checks every flag before it stops the running service, so a
  mistake leaves the installed service as it was. On Windows, `install`
  accepts only `--grant-user`; the worker role is installed on Linux.

**`GET /health`** gains `coordinator` (the NODE key, the time of the last
accepted heartbeat and the last error; `"enrolled": false` when not
enrolled; and `operational_mode`, the mode in force, with
`mode_from_coordinator` and `mode_received_at`) and, for a worker, `worker` (each `rpc-server`, its device, port,
state and process ID).

### Supported platforms (measured, December 2026)

| Bundle | Engine | Runs on | How it was checked |
|---|---|---|---|
| `linux-x64` | upstream llama.cpp Vulkan build | glibc 2.34+ with OpenSSL 3: Ubuntu 22.04+, Debian 12, RHEL 9, Fedora | Loaded and chatted with Ubuntu 22.04's and 24.04's own C/C++ libraries; refuses with a clear message on Ubuntu 20.04 (glibc 2.31) |
| `linux-arm64` | **built from source** (`scripts/build-llama-arm64.sh`: GCC 12 against an Ubuntu 22.04 sysroot of pinned packages; needs at most glibc 2.34 / GLIBCXX_3.4.30; no OpenSSL, no web UI), CPU only, CPU variants armv8.0–armv8.6 | glibc 2.35+: Ubuntu 22.04+ including Jetson JetPack 6 (Raspberry Pi OS 64-bit bookworm has glibc 2.36, so it should work; not tested) | Real daemon + engine chatted under QEMU with Ubuntu 22.04's and with 24.04's own libraries. The upstream arm64 binary needs glibc 2.38 and does not load on 22.04 |
| `mac-arm64` | upstream Metal build | macOS 13.3+ on Apple Silicon | Static check of load commands only; never executed |
| `win-x64` | upstream Vulkan build + app-local Visual C++ runtime | Windows 10/11 x64 | CI (`node-bundles.yml`) installs the service and chats with a test model on Windows Server. On Windows 10 22H2 the engine starts and finds an NVIDIA card through Vulkan |

The daemon itself is a static Go binary and has no C library dependency.
`llama-server` only listens on 127.0.0.1, requires a random per-run API key
that only the daemon holds (`--api-key-file`, kept under `<data dir>/run`),
and runs with `--no-ui`.
`scripts/check-node-bundle.py` enforces these floors at build time, and the
daemon's engine preflight (`engine_check` in `GET /health`) explains in plain
words when an engine cannot start on a machine.

### Not done yet

The following are not implemented:

- Signed and notarised installers (ADR-026): the bundled `.dylib`/`.dll`
  files must be signed with the app.
- The Coordinator's NODE-policy setting for the memory check.
- An Intel macOS bundle (`mac-x64`).
- A CUDA engine for Jetson GPUs (the arm64 engine is CPU only).
- `goreleaser`: bundles are built by `scripts/build-node-bundle.sh`.
- Host-safety modes and settings (#173 to #175).
- The rest of the agent on the NODE (ADR-050): [what there is](node-agent.md#still-to-come).
- Discovery, pairing codes and fleet tokens (ADR-048).
