# Modules of a Coordinator

**Status:** available

A Coordinator has a core that always runs, and parts that you choose. You can change the choice at any time. Turning a part off keeps its data.

```bash
./scripts/nettrades modules                  # what there is, and what is on
./scripts/nettrades modules add scanner      # turn one on
./scripts/nettrades modules remove speech    # turn one off
```

| Name | What it does | Without it | At first | Memory in use |
|---|---|---|---|---|
| `models` | An engine that answers on this computer | Other [AI servers](ai-router.md) answer | on | the size of the model and 1–2 GB |
| `documents` | Finds [documents](documents.md) by their meaning | They are found by their words | on | 0.2 GB |
| `speech` | Speech to text in the chat, with a [model that you choose](models-on-the-server.md#the-speech-model) | The chat has no microphone | on | 1 GB |
| `monitoring` | Prometheus, Grafana and alerts | No graphs and no alerts; the usage screen still works | on | 0.4 GB |
| `cluster` | [One model on several computers](rpc-clusters.md) | Each model has to fit on one computer | on | almost none |
| `scanner` | ClamAV checks [uploads](files.md) for malware | They aren't checked | off | 1–2 GB |

The Launcher's [Library](#in-the-launcher) does the same with buttons.

The core is what the others need: the database, sign-in, the secret store, the AI Router, the web pages, the reader of documents and the gateway to business systems.

## At the installation

`--modules` takes the names with commas between them:

```bash
./scripts/nettrades-setup.sh coordinator --modules=models,documents,scanner
```

Without it, everything is installed that is on at first. On an installation that is there already, `--upgrade --modules=…` changes the choice.

**A Coordinator without `models`** signs people in, applies your rules and sends each question to an AI server elsewhere. Add those servers in the administration. Until there is one, a question gets the answer that no computer can serve it. The Launcher offers this as *Sovereign AI Router*.

## In the Launcher

The **Deploy** tab shows what is installed on this computer and has one main button that fits its state: *Open*, *Start*, *Continue* or *Update*. Below it are the modules. On a new computer it shows the setups to choose from. *Custom* lets you choose the modules, and saves the choice as a file for another computer.

| Button | The command |
|---|---|
| Choose a setup, *Install* | `./scripts/nettrades-setup.sh coordinator --auto --modules=…`, with `--domain` and `--production` where they belong |
| *Continue* | the same without the modules: it goes on where it stopped |
| *Update* | `git pull --ff-only`, then `./scripts/nettrades-setup.sh coordinator --upgrade --auto` |
| *Repair* | `./scripts/nettrades-setup.sh coordinator --force --auto`; the data stays |
| *Start*, *Check*, *Back up* | `./scripts/nettrades start`, `doctor`, `backup` |
| *Add*, *Turn off* | `./scripts/nettrades modules add NAME`, `modules remove NAME` |

The Library compares the setup with the computer and shows the exact command before anything starts. How it runs depends on the computer:

- **Linux with a desktop:** in the Launcher. A window of the desktop asks for your password, and the Launcher never sees it. *Cancel* stops it, and *Continue* goes on later.
- **Windows:** in a terminal window in WSL, which asks for your password there. If WSL has a window for the password (`zenity`), it runs in the Launcher.
- **Linux without a desktop password window:** you copy the command into a terminal. `sudo apt install zenity` gives the computer such a window.
- **macOS:** a Coordinator runs on Linux, so the Launcher says so. The NODE on the Mac can join one.

## What happens when you turn one on

1. The memory and the disk of this computer are compared with what the module needs. If they are too small, nothing is changed. `--anyway` tries it all the same.
2. Its model is downloaded, if it has one.
3. Its services start. The command waits until they work.
4. Only then does the platform use them. If they don't start, the module is off again and everything is as it was.

Adding a module that is on already repairs it: services that don't run are started.

`nettrades status`, `nettrades doctor`, `verify-deployment.sh` and the automatic updates check the modules that are on. One that is on and doesn't run is a failure. One that is off isn't.

## How it works

- The catalogue is `deploy/docker/catalogue.json`. The installer, the command and the Launcher all read it.
- A module is a [profile of Docker Compose](https://docs.docker.com/compose/how-tos/profiles/). The names that are on stand in `COMPOSE_PROFILES` in `deploy/docker/.env`, so `docker compose` by hand sees the same choice.
- The Coordinator and the web pages get the names as `NETTRADES_MODULES`.

### Adding a module to the platform

1. Give its services in `deploy/docker/docker-compose.yaml` the profile with the module's name. No service of the core may depend on them.
2. Describe it in the catalogue:

    | Field | Meaning |
    |---|---|
    | `id`, `name`, `summary` | The name for commands, the name for people, and what it is good for |
    | `without` | What people notice when it is off |
    | `default` | On at first. Then also `COMPOSE_PROFILES` in `.env.example` and the two defaults of `NETTRADES_MODULES` change |
    | `services` | Its services in the Compose file |
    | `settings` | Lines of `.env` that count while it is on. A value of the administrator's own stays |
    | `needs` | Free memory and disk space in GB |
    | `docs` | The page that explains it |

3. Let the platform do without it: ask `platform_modules.on("name")`.

`src/core/tests/test_modules.py` checks that the catalogue, the Compose file and the installer agree.

What is planned stands under `planned`, with its issue or decision. It can't be installed.
