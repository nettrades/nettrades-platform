#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/train.py
# =============================================================================
# PURPOSE:
#   Trains a model with examples of the organisation, on this computer (#945).
#   `nettrades train` runs it. An optional part: nothing of it is downloaded
#   before somebody asks for it.
#
#       train.py list                    the tools and the models, and what is here
#       train.py install TOOL            get Unsloth or Axolotl
#       train.py remove TOOL             give its disk space back
#       train.py check FILE              read a file of examples, change nothing
#       train.py run NAME FILE           train, and make a model file for llama.cpp
#                 --tool unsloth|axolotl    (the one that is installed)
#                 --model ID                from `list`, or a folder of one's own
#                 --epochs, --rate, --rank, --length, --batch
#                 --on-processor            without a graphics card, to try it out
#                 --download-only           get what is needed, then stop
#
#   HOW A TRAINING GOES
#     1. Everything that can be refused is refused first: the examples, the
#        disk, the card and its free memory.
#     2. The base model and llama.cpp are downloaded once, each file checked
#        against the checksum in deploy/training/catalogue.json.
#     3. The tool runs in its makers' container. Without a network, without the
#        rights of an administrator of this computer, and it can write only to
#        the folder of this training.
#     4. finish.py makes the model file. `run` says where it is.
#   Interrupted? The same command again goes on: with what is downloaded, from
#   the last checkpoint, or only with step 4.
#
#   WHAT IT DOESN'T DO. It doesn't put the new model in front of people. A model
#   is compared with the one in use first (scripts/evals/gate.py, #239).
#
#   EXAMPLES: one JSON object in each line, as scripts/evals/feedback.py writes
#   them and the OpenAI API uses them:
#       {"messages": [{"role": "user", "content": "..."},
#                     {"role": "assistant", "content": "..."}]}
#   The model reads the question and learns to write the answer. An example with
#   something that looks like a key, a password, an e-mail address or a number of
#   a person is left out. That finds forms, not names: read the file yourself.
#
#   FOLDER: deploy/docker/training-data (only its owner can open it)
#       models/ID/     base models            llama.cpp/   sources and programs
#       NAME/          one training: examples/, out/NAME.gguf, log.txt
#
# ENVIRONMENT:
#   NETTRADES_TRAINING_DIR   another folder than deploy/docker/training-data
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""Train a model with your own examples, on this computer."""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import string
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ROOT / "deploy" / "training"
sys.path.insert(0, str(ROOT / "scripts" / "evals"))
from feedback import PRIVATE

GB = 1024**3
FEWEST = 10  # with fewer examples nothing useful is learned
ROLES = ("system", "user", "assistant")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,62}")
SLOW_SECONDS = 120  # a download that stands still so long has failed


class Refused(Exception):
    """It can't be done; the text says why and what to do."""


def say(text=""):
    print(text, flush=True)


def catalogue():
    return json.loads((PROGRAMS / "catalogue.json").read_text(encoding="utf-8"))


def one_of(kind, wanted):
    there = {x["id"]: x for x in catalogue()[kind]}
    if wanted not in there:
        raise Refused(f"There is no {wanted!r}. There are: {', '.join(there)}.")
    return there[wanted]


def folder():
    own = os.environ.get("NETTRADES_TRAINING_DIR")
    place = Path(own) if own else ROOT / "deploy" / "docker" / "training-data"
    place.mkdir(parents=True, exist_ok=True, mode=0o700)
    return place.resolve()


# ── This computer ───────────────────────────────────────────────────────────
def docker(*args, **more):
    try:
        return subprocess.run(["docker", *args], **more)
    except FileNotFoundError:
        raise Refused(
            "Docker isn't installed. The Coordinator's installer installs it."
        ) from None


def installed(tool):
    done = docker("image", "inspect", tool["image"], capture_output=True)
    return done.returncode == 0


def cards():
    """The NVIDIA cards: total and free memory in GB, and the driver."""
    ask = "--query-gpu=name,memory.total,memory.free,driver_version"
    try:
        out = subprocess.run(
            ["nvidia-smi", ask, "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in out.stdout.splitlines() if out.returncode == 0 else []:
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 4 and parts[1].isdigit() and parts[2].isdigit():
            name, total, free, driver = parts
            found.append(
                {
                    "name": name,
                    "total": int(total) / 1024,
                    "free": int(free) / 1024,
                    "driver": int(driver.split(".")[0] or 0),
                }
            )
    return found


def memory_gb():
    text = Path("/proc/meminfo").read_text()
    return int(re.search(r"^MemAvailable:\s+(\d+)", text, re.M)[1]) * 1024 / GB


def needs_disk(place, gb, what):
    free = shutil.disk_usage(place).free / GB
    if free < gb:
        raise Refused(
            f"{what} needs {gb:.0f} GB of disk space; {free:.0f} GB are free."
        )


def fits(tool, model, on_processor):
    """Refuses a computer that can't do it. Returns the cards to use."""
    processor = platform.machine()
    if platform.system() != "Linux" or processor not in tool["processors"]:
        raise Refused(f"{tool['name']} runs on Linux with {tool['processors']}.")
    if on_processor:
        if (free := memory_gb()) < model["memory_gb"]:
            raise Refused(
                f"Training {model['name']} on the processor needs about"
                f" {model['memory_gb']} GB of memory; {free:.0f} GB are free."
            )
        return []
    there = cards()
    if not there:
        raise Refused(
            "No NVIDIA graphics card was found (nvidia-smi). To try it out with a"
            " small model, add --on-processor."
        )
    if (driver := min(c["driver"] for c in there)) < tool["driver"]:
        raise Refused(
            f"{tool['name']} needs the NVIDIA driver {tool['driver']} or newer; this"
            f" is {driver}."
        )
    if tool["id"] == "unsloth":
        there = [max(there, key=lambda c: c["free"])]
    free = sum(c["free"] for c in there)
    if free < model["card_gb"]:
        text = (
            f"Training {model['name']} needs about {model['card_gb']} GB of free"
            f" graphics memory; {free:.1f} GB are free."
        )
        if sum(c["total"] for c in there) >= model["card_gb"]:
            text += (
                " The card is large enough, but something uses it, maybe the model that"
                " answers people. Training never stops that by itself. Train on another"
                " computer, or when nobody needs the model."
            )
        raise Refused(text)
    return there


# ── Downloads ───────────────────────────────────────────────────────────────
def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(url, path, wanted, size=0):
    """One file. It has its name only when it is complete and right."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    say(f"  {path.name}" + (f" ({size / GB:.1f} GB)" if size > GB / 10 else ""))
    for attempt in range(3):
        have = part.stat().st_size if part.exists() else 0
        ask = urllib.request.Request(url, headers={"Range": f"bytes={have}-"})
        try:
            with urllib.request.urlopen(ask, timeout=SLOW_SECONDS) as got:
                # 206: it goes on where it stopped. Otherwise from the beginning.
                with open(part, "ab" if got.status == 206 else "wb") as f:
                    shutil.copyfileobj(got, f, 1 << 20)
        except urllib.error.HTTPError as e:
            if e.code != 416:  # 416: all of it is here already
                failure = e
                continue
        except OSError as e:
            failure = e
            continue
        if sha256(part) == wanted:
            part.replace(path)
            return
        part.unlink()
        failure = "it isn't the file that was expected (checksum)"
    raise Refused(f"{url} couldn't be downloaded: {failure}. Run the command again.")


def unpack(archive, place):
    """The content of a .tar.gz below its one top folder."""
    new = place.with_name(place.name + ".new")
    shutil.rmtree(new, ignore_errors=True)
    with tarfile.open(archive) as tar:
        tar.extractall(new, filter="data")
    (top,) = new.iterdir()
    top.replace(place)
    new.rmdir()
    archive.unlink()


def get_engine():
    """The sources and the programs of llama.cpp, for finish.py."""
    engine = catalogue()["llama.cpp"]
    home = folder() / "llama.cpp" / engine["version"]
    wanted = {"source": engine["source"]}
    wanted["programs"] = engine["programs"][platform.machine()]
    for name, what in wanted.items():
        if not (home / name).exists():
            archive = home / f"{name}.tar.gz"
            fetch(what["url"], archive, what["sha256"])
            unpack(archive, home / name)
    return home / "source", home / "programs"


def get_model(wanted):
    """The folder of a base model, and what is known about it."""
    own = Path(wanted)
    if own.is_dir():
        if not (own / "config.json").exists() or not list(own.glob("*.safetensors")):
            raise Refused(
                f"{own} holds no model: config.json and *.safetensors are missing."
            )
        size = sum(f.stat().st_size for f in own.glob("*.safetensors")) / GB
        # 4 bits for each of its 16, and as much again for what is learned.
        return own.resolve(), {
            "id": own.name,
            "name": own.name,
            "card_gb": round(size * 0.5 + 2, 1),
            "memory_gb": round(size * 3 + 2),
        }
    model = one_of("models", wanted)
    return folder() / "models" / model["id"], model


def download_model(model, place):
    left = [f for f in model.get("files", ()) if not (place / f["file"]).exists()]
    if not left:
        return
    size = sum(f["bytes"] for f in left)
    needs_disk(folder(), size / GB + 1, f"The download of {model['name']}")
    say(f"Getting {model['name']} ({model['licence']}) ...")
    for f in left:
        fetch(model["url"] + f["file"], place / f["file"], f["sha256"], f["bytes"])


# ── Examples ────────────────────────────────────────────────────────────────
def wrong(line):
    """Why this isn't an example, or None."""
    try:
        messages = json.loads(line)["messages"]
        roles = [m["role"] for m in messages]
        texts = [m["content"] for m in messages]
    except (ValueError, KeyError, TypeError):
        return 'no {"messages": [{"role", "content"}, ...]}'
    if not all(isinstance(t, str) and t.strip() for t in texts):
        return "a message without text"
    if not set(roles) <= set(ROLES):
        return f"a role other than {', '.join(ROLES)}"
    talk = [r for r in roles if r != "system"]
    if "system" in roles[1:] or talk != ["user", "assistant"] * (len(talk) // 2):
        return "user and assistant must take turns, and the assistant comes last"
    return None if talk else "no question and answer"


def read_examples(path):
    """The examples that can be used, and why the others can't."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Refused(f"{path} can't be read: {e}") from None
    good, seen, double, private = [], set(), 0, []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        why = wrong(line)
        if why:
            raise Refused(f"Line {number} of {path}: {why}.")
        messages = [
            {"role": m["role"], "content": m["content"]}
            for m in json.loads(line)["messages"]
        ]
        clean = json.dumps({"messages": messages}, ensure_ascii=False)
        if any(PRIVATE.search(m["content"]) for m in messages):
            private.append(number)
        elif clean in seen:
            double += 1
        else:
            seen.add(clean)
            good.append(clean)
    return good, double, private


def check(path):
    good, double, private = read_examples(path)
    say(f"{len(good)} examples can be used.")
    if double:
        say(f"{double} are there twice and count once.")
    if private:
        lines = ", ".join(map(str, private[:10])) + (" ..." if private[10:] else "")
        say(
            f"{len(private)} are left out, because they seem to hold a key, a password,"
            f" an e-mail address or a number of a person: line {lines}."
        )
    if len(good) < FEWEST:
        raise Refused(
            f"At least {FEWEST} examples are needed; some hundreds are better."
        )
    say("Names of people aren't found by this check. Read the examples yourself.")
    return good


# ── Training ────────────────────────────────────────────────────────────────
def axolotl_settings(s, n_cards):
    """axolotl.yaml with the settings, without the blocks that don't fit."""
    keep = {
        "a card": n_cards > 0,
        "no card": n_cards == 0,
        "several cards": n_cards > 1,
    }
    lines, skipping = [], False
    for line in (PROGRAMS / "axolotl.yaml").read_text(encoding="utf-8").splitlines():
        mark = line.removeprefix("# ")
        if line.startswith("# ") and mark in keep:
            skipping = not keep[mark]
        elif line == "# end":
            skipping = False
        elif not skipping:
            lines.append(line)
    return string.Template("\n".join(lines) + "\n").substitute(
        ADAPTER="qlora" if n_cards else "lora",
        RANK=s["rank"],
        ALPHA=s["rank"] * 2,
        LENGTH=s["length"],
        BATCH=s["batch"],
        ACCUMULATE=s["accumulate"],
        EPOCHS=s["epochs"],
        STEPS=s["steps"] or "",
        RATE=s["rate"],
        SEED=s["seed"],
        SAVE_EVERY=s["save_every"],
        RESUME=str(s["resume"]).lower(),
    )


def container(name, tool, home, mounts, command, use_cards, log):
    """Runs one step in the container of the tool. The only way in and out are
    the folders that are mounted."""
    args = ["run", "--rm", f"--name=nettrades-train-{name}", "--network=none"]
    args += ["--cap-drop=ALL", "--security-opt=no-new-privileges", "--read-only"]
    args += ["--tmpfs=/tmp:exec", "--shm-size=2g", "--pids-limit=4096"]
    # Half of the processor stays for everything else on this computer.
    threads = max((os.cpu_count() or 2) // 2, 1)
    args += [f"--cpus={threads}", f"--env=OMP_NUM_THREADS={threads}"]
    for setting in (
        "HOME=/tmp",
        "HF_HOME=/tmp/hf",
        "HF_HUB_OFFLINE=1",
        "TOKENIZERS_PARALLELISM=false",
        "AXOLOTL_DO_NOT_TRACK=1",
        "WANDB_DISABLED=true",
    ):
        args.append(f"--env={setting}")
    if use_cards:
        args.append("--gpus=all")
    else:
        args.append("--env=UNSLOTH_SKIP_GPU_CHECK=1")
    # Axolotl's image keeps its Python where only root can read it, so it is
    # root in there. Of root's rights it has one, to read and write whatever the
    # owner: give_back hands its files to the person who started it, and the
    # next step has to read them. It reaches only the folders that are mounted.
    if tool["id"] == "axolotl":
        args += ["--user=0:0", "--cap-add=DAC_OVERRIDE"]
    else:
        args.append(f"--user={os.getuid()}:{os.getgid()}")
    for inside, outside in mounts.items():
        args.append(f"--volume={outside}:{inside}:ro")
    args.append(f"--volume={home / 'out'}:/out")
    args += [f"--entrypoint={command[0]}", tool["image"], *command[1:]]
    with open(log, "ab") as f:
        running = None
        try:
            running = subprocess.Popen(
                ["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            )
            for chunk in iter(lambda: running.stdout.read1(1 << 16), b""):
                f.write(chunk)
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
            code = running.wait()
        except KeyboardInterrupt:
            docker("stop", f"nettrades-train-{name}", capture_output=True)
            raise Refused(
                "Stopped. The same command again goes on from the last checkpoint."
            ) from None
        finally:
            give_back(tool, home)
    return code


def give_back(tool, home):
    """What root wrote in Axolotl's container belongs to who started this."""
    if tool["id"] != "axolotl" or os.getuid() == 0:
        return
    owner = f"{os.getuid()}:{os.getgid()}"
    docker(
        "run", "--rm", "--network=none", "--cap-drop=ALL", "--cap-add=CHOWN",
        "--security-opt=no-new-privileges", "--read-only", "--user=0:0",
        f"--volume={home / 'out'}:/out", "--entrypoint=chown", tool["image"],
        "-R", "--no-dereference", owner, "/out",
        check=True,
    )  # fmt: skip


def prepare(args, examples, tool, model, n_cards):
    """The folder of this training. The same name again is the same training."""
    home = folder() / args.name
    settings = {
        "tool": tool["id"],
        "image": tool["image"],
        "model": model["id"],
        "examples": hashlib.sha256("\n".join(examples).encode()).hexdigest(),
        "length": args.length,
        "rank": args.rank,
        "batch": args.batch,
        # The step that learns sees 8 examples, however many fit at once.
        "accumulate": max(8 // args.batch, 1),
        "epochs": args.epochs,
        "steps": 0,
        "rate": args.rate,
        "save_every": 50,
        "seed": 1,
        "on_processor": n_cards == 0,
    }
    noted = home / "settings.json"
    if noted.exists():
        before = json.loads(noted.read_text())
        before.pop("resume")
        if before != settings:
            other = sorted(k for k in settings if before.get(k) != settings[k])
            raise Refused(
                f"There is a training {args.name!r} with other settings"
                f" ({', '.join(other)}). Give this one another name."
            )
    checkpoints = home / "out" / "checkpoints"
    settings["resume"] = any(checkpoints.glob("checkpoint-*"))
    (home / "examples").mkdir(parents=True, exist_ok=True)
    (home / "out").mkdir(exist_ok=True)
    if tool["id"] == "axolotl":
        (home / "out").chmod(0o777)  # the folder above it is only its owner's
    (home / "examples" / "examples.jsonl").write_text(
        "\n".join(examples) + "\n", encoding="utf-8"
    )
    (home / "axolotl.yaml").write_text(axolotl_settings(settings, n_cards))
    noted.write_text(json.dumps(settings, indent=1) + "\n")
    return home


def choose_tool(wanted):
    if wanted:
        tool = one_of("tools", wanted)
        if not installed(tool):
            raise Refused(
                f"{tool['name']} isn't installed: nettrades train install {wanted}"
            )
        return tool
    there = [t for t in catalogue()["tools"] if installed(t)]
    if not there:
        raise Refused("No tool is installed yet: nettrades train install unsloth")
    return there[0]


def run(args):
    if not NAME.fullmatch(args.name) or args.name in ("models", "llama.cpp"):
        raise Refused("The name may have small letters, digits, dots, - and _ only.")
    examples = check(args.examples)
    tool = choose_tool(args.tool)
    base, model = get_model(args.model)
    use = fits(tool, model, args.on_processor)
    size = sum(f["bytes"] for f in model.get("files", ())) / GB
    needs_disk(folder(), size * 3 + 2, "The training, with its model files,")
    download_model(model, base)
    source, programs = get_engine()
    if args.download_only:
        say("Everything that is needed is here.")
        return
    home = prepare(args, examples, tool, model, len(use))
    result, log = home / "out" / f"{args.name}.gguf", home / "log.txt"
    if result.exists():
        say(f"This training is complete already: {result}")
        return
    complete = home / "trained"
    if not complete.exists():
        where = ", ".join(c["name"] for c in use) or "the processor"
        say(f"Training {model['name']} with {len(examples)} examples on {where} ...")
        mounts = {"/base": base, "/examples": home / "examples", "/program": PROGRAMS}
        if tool["id"] == "unsloth":
            mounts["/settings.json"] = home / "settings.json"
            command = ["python", "/program/unsloth_train.py"]
        else:
            mounts["/axolotl.yaml"] = home / "axolotl.yaml"
            command = ["axolotl", "train", "/axolotl.yaml"]
        code = container(args.name, tool, home, mounts, command, use, log)
        if code:
            raise Refused(
                f"The training ended with an error ({code}). The end of {log} says why."
            )
        complete.touch()
    say("Making the model file ...")
    mounts = {"/base": base, "/program": PROGRAMS}
    mounts |= {"/llama.cpp": source, "/engine": programs}
    command = ["python", "/program/finish.py", args.name]
    code = container(args.name, tool, home, mounts, command, [], log)
    if code or not result.exists():
        raise Refused(
            f"The model file couldn't be made ({code}). See the end of {log}."
        )
    say()
    say(f"Complete: {result}")
    say("Compare it with the model in use before people get it:")
    say("docs/user/train-a-model.md")


# ── The other commands ──────────────────────────────────────────────────────
def show():
    say("Tools (nettrades train install NAME)")
    for t in catalogue()["tools"]:
        state = "installed" if installed(t) else f"{t['download_gb']} GB to download"
        say(f"  {t['id']:<14} {t['name']}, for {t['for']}: {state}")
    say("Models (--model NAME, or a folder of your own)")
    for m in catalogue()["models"]:
        here = (folder() / "models" / m["id"] / m["files"][0]["file"]).exists()
        size = sum(f["bytes"] for f in m["files"]) / GB
        state = "here" if here else f"{size:.1f} GB to download"
        say(f"  {m['id']:<14} about {m['card_gb']} GB of graphics memory: {state}")
    for c in cards():
        say(f"Graphics card: {c['name']}, {c['free']:.1f} of {c['total']:.0f} GB free")


def install(name):
    tool = one_of("tools", name)
    if platform.machine() not in tool["processors"]:
        raise Refused(f"There is no {tool['name']} for this processor.")
    if installed(tool):
        say(f"{tool['name']} is installed already.")
        return
    done = docker(
        "info", "--format", "{{.DockerRootDir}}", capture_output=True, text=True
    )
    if done.returncode:
        raise Refused(f"Docker doesn't answer: {done.stderr.strip()}")
    root = Path(done.stdout.strip())
    place = root if root.is_dir() else folder()
    needs_disk(place, tool["download_gb"] + tool["disk_gb"], tool["name"])
    say(
        f"Getting {tool['name']} {tool['version']}: {tool['download_gb']} GB to"
        f" download, {tool['disk_gb']} GB on the disk ..."
    )
    if docker("pull", tool["image"]).returncode:
        raise Refused("It couldn't be downloaded. What is there is kept: try again.")
    say(f"{tool['name']} is installed.")


def remove(name):
    tool = one_of("tools", name)
    if not installed(tool):
        say(f"{tool['name']} isn't installed.")
        return
    if docker("image", "rm", tool["image"]).returncode:
        raise Refused("It couldn't be removed, maybe because it trains at this moment.")
    say(f"{tool['name']} is removed. Trainings, models and results stay in {folder()}.")


@contextlib.contextmanager
def alone():
    """Two trainings at once would take each other's memory."""
    with open(folder() / ".lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("A training or an installation is running already.") from None
        yield


def main(argv=None):
    parser = argparse.ArgumentParser(prog="nettrades train", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="the tools and the models")
    for name, text in (("install", "get a tool"), ("remove", "delete a tool")):
        commands.add_parser(name, help=text).add_argument("tool")
    commands.add_parser("check", help="read examples").add_argument("examples")
    r = commands.add_parser("run", help="train a model")
    r.add_argument("name", help="a name for the new model")
    r.add_argument("examples", help="a file with one example in each line")
    r.add_argument("--tool")
    r.add_argument("--model", default="qwen3-4b")
    r.add_argument("--epochs", type=int, default=3, help="how often all are read")
    r.add_argument("--rate", type=float, default=2e-4, help="how fast it learns")
    r.add_argument("--rank", type=int, default=16, help="how much it can learn")
    r.add_argument("--length", type=int, default=2048, help="longest, in tokens")
    r.add_argument("--batch", type=int, default=2, help="examples at once")
    r.add_argument("--on-processor", action="store_true")
    r.add_argument("--download-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            show()
        elif args.command == "check":
            check(args.examples)
        else:
            for number in ("epochs", "rate", "rank", "length", "batch"):
                if getattr(args, number, 1) <= 0:
                    raise Refused(f"--{number} must be more than 0.")
            with alone():
                if args.command == "run":
                    run(args)
                else:
                    {"install": install, "remove": remove}[args.command](args.tool)
    except Refused as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
