#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/train.py
# =============================================================================
# PURPOSE:
#   Trains a model with examples of the organisation, on this computer (#945).
#   `nettrades train` runs it. An optional part: nothing of it is downloaded
#   before somebody asks for it.
#
#       train.py list                    the models, and what is here
#       train.py install                 get what trains them
#       train.py remove                  give its disk space back
#       train.py check FILE              read a file of examples, change nothing
#       train.py run NAME FILE           train, and make a model file for llama.cpp
#                 --model ID                from `list`, or a folder of one's own
#                 --epochs, --rate, --rank, --length, --batch
#                 --on-processor            without a graphics card, to try it out
#                 --download-only           get what is needed, then stop
#       train.py ask NAME FILE           ask a complete training questions: FILE has
#                                        {"id": "question", ...}, and the answers are
#                                        in out/answers.json
#       train.py folder NAME             a complete training once more, as the folder
#                                        that NVIDIA Dynamo, vLLM and SGLang load
#
#   HOW A TRAINING GOES
#     1. Everything that can be refused is refused first: the examples, the
#        disk, the card and its free memory.
#     2. The base model and llama.cpp are downloaded once, each file checked
#        against the checksum in deploy/training/catalogue.json.
#     3. train_adapter.py runs in a container. Without a network, without the
#        rights of an administrator of this computer, and it can write only to
#        the folder of this training.
#     4. finish.py makes the model file. `run` says where it is.
#   Interrupted? The same command again goes on: with what is downloaded, from
#   the last checkpoint, or only with step 4.
#
#   THE IMAGE of that container is built on this computer from deploy/training:
#   libraries that are free to use in a commercial product, each with a fixed
#   version and checksum. Its name has a part that is made from those files, so
#   after an update of NETTRADES that changes them, `install` builds a new one.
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
#       NAME/          one training: examples/, out/NAME.gguf, log.txt,
#                      and out/NAME/ after `folder`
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
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ROOT / "deploy" / "training"
sys.path.insert(0, str(ROOT / "src" / "core"))
from training_examples import FEWEST, Wrong, is_name, read

GB = 1024**3
IMAGE = "nettrades/training"
# PyTorch's packages are for these. They bring CUDA 13, which needs this driver.
PROCESSORS = ("x86_64", "aarch64")
DRIVER = 580
DOWNLOAD_GB = 4
KEPT_GB, DISK_GB = 11, 21  # what stays, and what the build needs (measured)
# The examples that one step learns from. Measured with steps of 2: 3.5 times as slow,
# nothing learned better, and more of the rest forgotten.
STEP = 8
ROOM_GB = 3  # of graphics memory, for the work beside the model itself
# How often all examples are read when nobody says it: at most, and for a few ones.
MOST_EPOCHS, FEW_EPOCHS, READINGS = 10, 40, 400
TOO_MANY = 42  # what train_adapter.py says when the graphics memory is too small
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


def image():
    """The name of the image, with what it is made from."""
    made_from = hashlib.sha256()
    for name in ("Dockerfile", "requirements.txt", "licences.py"):
        made_from.update((PROGRAMS / name).read_bytes())
    return f"{IMAGE}:{made_from.hexdigest()[:16]}"


def installed():
    return docker("image", "inspect", image(), capture_output=True).returncode == 0


def cards():
    """The NVIDIA cards: total and free memory in GB, and the driver."""
    ask = "--query-gpu=uuid,name,memory.total,memory.free,driver_version"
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
        if len(parts) == 5 and parts[2].isdigit() and parts[3].isdigit():
            uuid, name, total, free, driver = parts
            found.append(
                {
                    "uuid": uuid,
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


def right_computer():
    if platform.system() != "Linux" or platform.machine() not in PROCESSORS:
        raise Refused(f"Training runs on Linux with {' or '.join(PROCESSORS)}.")


def fits(model, on_processor):
    """Refuses a computer that can't do it. Returns the cards to use."""
    right_computer()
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
    if (driver := min(c["driver"] for c in there)) < DRIVER:
        raise Refused(
            f"Training needs the NVIDIA driver {DRIVER} or newer; this is {driver}."
        )
    # One card is the quickest. Several share a model that is too big for one: they
    # work one after the other, and each needs some room of its own.
    best = max(there, key=lambda c: c["free"])
    if best["free"] >= model["card_gb"]:
        return [best]
    free = sum(c["free"] for c in there) - (len(there) - 1)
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
def read_examples(path):
    """The examples that can be used, and why the others can't."""
    try:
        return read(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise Refused(f"{path} can't be read: {e}") from None
    except Wrong as e:
        raise Refused(f"Line {e.line} of {path}: {e.why}.") from None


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
def container(name, home, mounts, command, use, log):
    """Runs one step in the container. The only way in and out are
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
        # Transformers would fetch ready-made code for a graphics card from the
        # internet, and not start without it. What trains is in the image only.
        "USE_HUB_KERNELS=NO",
        "TOKENIZERS_PARALLELISM=false",
    ):
        args.append(f"--env={setting}")
    if use:  # Docker reads the value as CSV, so a list stands in quotes
        args.append(f'--gpus="device={",".join(c["uuid"] for c in use)}"')
    args.append(f"--user={os.getuid()}:{os.getgid()}")
    for inside, outside in mounts.items():
        args.append(f"--volume={outside}:{inside}:ro")
    args.append(f"--volume={home / 'out'}:/out")
    args += [f"--entrypoint={command[0]}", image(), *command[1:]]
    # One that was left when this program was killed: only one training at a time is
    # allowed (alone), so nobody uses it.
    docker("rm", "--force", f"nettrades-train-{name}", capture_output=True)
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
    return code


def held_out(examples):
    """How many examples stay aside when nobody said how often all are read. After
    every half pass the model is asked those, and the training ends when it no longer
    gets better at them: from there on it would only learn the others by heart. That
    helps nobody, and a model that knows texts by heart may also repeat them. Of few
    examples none can be spared."""
    return min(examples // 10, 100) if examples >= 50 else 0


def epochs_for(examples):
    """How often all examples are read at most. A few ones more often: after some
    steps a model has seen them, and not learned them."""
    return min(max(MOST_EPOCHS, math.ceil(READINGS / examples)), FEW_EPOCHS)


def learn(args, home, base, model, use, log):
    """Trains. How many examples are read at once changes the time and the memory,
    and not the result: the step that learns sees 8 of them either way. So it starts
    with many, and when the graphics card has no room for that, it goes on with half.

    The model is trained as people get it, in full, when the cards have room for it.
    Else it is loaded with 4 bits for each number. That needs a third of the memory,
    but it isn't quite the same model: what is learned on it is a little less sure
    afterwards (measured: a word that was sure to 99 % was sure to 35 %)."""
    mounts = {"/base": base, "/examples": home / "examples", "/program": PROGRAMS}
    mounts["/settings.json"] = home / "now.json"
    settings = json.loads((home / "settings.json").read_text())
    batch = args.batch or STEP
    size = sum(f.stat().st_size for f in base.glob("*.safetensors")) / GB
    four_bits = bool(use) and sum(c["free"] for c in use) < size + ROOM_GB
    while True:
        resume = any((home / "out" / "checkpoints").glob("checkpoint-*"))
        now = {"batch": batch, "accumulate": max(STEP // batch, 1), "resume": resume}
        now["four_bits"] = four_bits
        mounts["/settings.json"].write_text(json.dumps(settings | now, indent=1) + "\n")
        command = ["python", "/program/train_adapter.py"]
        code = container(args.name, home, mounts, command, use, log)
        if code != TOO_MANY:
            break
        if batch > 1 and not args.batch:
            batch //= 2
        elif not four_bits:
            four_bits, batch = True, args.batch or STEP
        else:
            break
        how = f"{batch} at once" + (", and the model in 4 bits" if four_bits else "")
        say(f"The graphics memory is too small for that. It goes on with {how} ...")
    if code:
        why = (
            "The graphics memory is too small for this model and these examples."
            " Take a smaller model or a smaller --length"
            if code == TOO_MANY
            else f"The training ended with an error ({code})"
        )
        raise Refused(f"{why}. The end of {log} says more.")


def prepare(args, examples, model, n_cards):
    """The folder of this training. The same name again is the same training."""
    home = folder() / args.name
    settings = {
        "image": image(),
        "model": model["id"],
        "examples": hashlib.sha256("\n".join(examples).encode()).hexdigest(),
        "length": args.length,
        "rank": args.rank,
        "batch": args.batch,
        "epochs": args.epochs or epochs_for(len(examples)),
        "held_out": 0 if args.epochs else held_out(len(examples)),
        "steps": 0,
        "rate": args.rate,
        "save_every": 50,
        "seed": 1,
        "on_processor": n_cards == 0,
    }
    noted = home / "settings.json"
    if noted.exists():
        before = json.loads(noted.read_text())
        if before != settings:
            other = sorted(k for k in settings if before.get(k) != settings[k])
            raise Refused(
                f"There is a training {args.name!r} with other settings"
                f" ({', '.join(other)}). Give this one another name."
            )
    (home / "examples").mkdir(parents=True, exist_ok=True)
    (home / "out").mkdir(exist_ok=True)
    (home / "examples" / "examples.jsonl").write_text(
        "\n".join(examples) + "\n", encoding="utf-8"
    )
    noted.write_text(json.dumps(settings, indent=1) + "\n")
    return home


def finish(name, home, base, mounts, *only):
    """What people use, made from the model and what was learned (finish.py)."""
    result = home / "out" / (name if only else f"{name}.gguf")
    mounts = {"/base": base, "/program": PROGRAMS} | mounts
    command, log = ["python", "/program/finish.py", name, *only], home / "log.txt"
    code = container(name, home, mounts, command, [], log)
    if code or not result.exists():
        raise Refused(
            f"The model file couldn't be made ({code}). See the end of {log}."
        )
    return result


def make_folder(name):
    """A complete training as the folder that vLLM, SGLang and Dynamo load."""
    home = folder() / name
    if not is_name(name) or not (home / "out" / f"{name}.gguf").exists():
        raise Refused(f"There is no complete training {name!r}.")
    result = home / "out" / name
    if not result.exists():
        if not installed():
            raise Refused(
                "What trains models isn't installed, or an update has changed it:"
                " nettrades train install"
            )
        base = Path((home / "trained").read_text())
        if not base.is_dir():
            raise Refused(f"The model that was trained isn't in {base} any more.")
        size = sum(f.stat().st_size for f in base.glob("*.safetensors")) / GB
        needs_disk(folder(), size + 2, "The folder, with the whole model,")
        say("Making the folder ...")
        finish(name, home, base, {}, "folder")
    say(f"Complete: {result}")


def ask(name, questions):
    """Asks the model file of a complete training, on the processor (ask.py)."""
    home, file = folder() / name, Path(questions).resolve()
    result = home / "out" / f"{name}.gguf"
    if not is_name(name) or not result.exists():
        raise Refused(f"There is no complete training {name!r}.")
    if not file.is_file():
        raise Refused(f"{questions} can't be read.")
    if not installed():
        raise Refused(
            "What trains models isn't installed, or an update has changed it:"
            " nettrades train install"
        )
    _, programs = get_engine()
    for old in ("answers.json", "asked.json"):
        (home / "out" / old).unlink(missing_ok=True)
    mounts = {"/engine": programs, "/program": PROGRAMS, "/questions.json": file}
    mounts["/model.gguf"], log = result, home / "asked.txt"
    say("Asking ...")
    code = container(name, home, mounts, ["python", "/program/ask.py"], [], log)
    if code:
        raise Refused(f"The model gave no answers ({code}). See the end of {log}.")
    say(f"Complete: {home / 'out' / 'answers.json'}")


def run(args):
    if not is_name(args.name):
        raise Refused("The name may have small letters, digits, dots, - and _ only.")
    examples = check(args.examples)
    if not installed():
        raise Refused(
            "What trains models isn't installed, or an update has changed it:"
            " nettrades train install"
        )
    base, model = get_model(args.model)
    use = fits(model, args.on_processor)
    size = sum(f["bytes"] for f in model.get("files", ())) / GB
    needs_disk(folder(), size * 3 + 2, "The training, with its model files,")
    download_model(model, base)
    source, programs = get_engine()
    if args.download_only:
        say("Everything that is needed is here.")
        return
    home = prepare(args, examples, model, len(use))
    result, log = home / "out" / f"{args.name}.gguf", home / "log.txt"
    if result.exists():
        shutil.rmtree(home / "examples")
        say(f"This training is complete already: {result}")
        return
    complete = home / "trained"
    if not complete.exists():
        where = ", ".join(c["name"] for c in use) or "the processor"
        say(f"Training {model['name']} with {len(examples)} examples on {where} ...")
        learn(args, home, base, model, use, log)
        complete.write_text(str(base))  # finish.py adds what was learned to it
    say("Making the model file ...")
    finish(args.name, home, base, {"/llama.cpp": source, "/engine": programs})
    # Nobody needs them any more, and people wrote them. A file of the
    # administrator stays where it is; this was a copy.
    shutil.rmtree(home / "examples")
    say()
    say(f"Complete: {result}")
    say("Compare it with the model in use before people get it:")
    say("docs/user/train-a-model.md")


# ── The other commands ──────────────────────────────────────────────────────
def show():
    state = "installed" if installed() else "not installed (nettrades train install)"
    say(f"What trains models: {state}")
    say("Models (--model NAME, or a folder of your own)")
    for m in catalogue()["models"]:
        here = (folder() / "models" / m["id"] / m["files"][0]["file"]).exists()
        size = sum(f["bytes"] for f in m["files"]) / GB
        state = "here" if here else f"{size:.1f} GB to download"
        say(f"  {m['id']:<14} about {m['card_gb']} GB of graphics memory: {state}")
    for c in cards():
        say(f"Graphics card: {c['name']}, {c['free']:.1f} of {c['total']:.0f} GB free")


def images():
    """Ours on this computer: this one, and those from before an update."""
    ask = ("image", "ls", "--format", "{{.Repository}}:{{.Tag}}", IMAGE)
    return docker(*ask, capture_output=True, text=True).stdout.split()


def forget_steps():
    """Deletes what Docker keeps of our own builds, and of no others. It is as large
    as the image, and the next version has other libraries anyway."""
    ours = "description~=nettrades-training"
    docker(
        "builder", "prune", "--all", "--force", "--filter", ours, capture_output=True
    )


def install():
    right_computer()
    if installed():
        say("It is installed already.")
        return
    done = docker(
        "info", "--format", "{{.DockerRootDir}}", capture_output=True, text=True
    )
    if done.returncode:
        raise Refused(f"Docker doesn't answer: {done.stderr.strip()}")
    root = Path(done.stdout.strip())
    place = root if root.is_dir() else folder()
    needs_disk(place, DOWNLOAD_GB + DISK_GB, "What trains models")
    say(
        f"Building what trains models: {DOWNLOAD_GB} GB to download, {KEPT_GB} GB on"
        " the disk. NVIDIA's libraries are in it, under NVIDIA's own terms ..."
    )
    before = images()
    if docker("build", f"--tag={image()}", str(PROGRAMS)).returncode:
        raise Refused(
            "It couldn't be built; the lines above say why. Nothing was changed: try"
            " again."
        )
    for old in before:
        docker("image", "rm", old, capture_output=True)
    forget_steps()
    say("It is installed.")


def remove():
    there = images()
    if not there:
        say("It isn't installed.")
        return
    if docker("image", "rm", *there).returncode:
        raise Refused("It couldn't be removed, maybe because it trains at this moment.")
    forget_steps()
    say(f"It is removed. Trainings, models and results stay in {folder()}.")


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
    commands.add_parser("list", help="the models, and what is here")
    commands.add_parser("install", help="get what trains models")
    commands.add_parser("remove", help="delete it again")
    commands.add_parser("check", help="read examples").add_argument("examples")
    r = commands.add_parser("run", help="train a model")
    r.add_argument("name", help="a name for the new model")
    r.add_argument("examples", help="a file with one example in each line")
    r.add_argument("--model", default="qwen3-4b")
    r.add_argument(
        "--epochs",
        type=int,
        default=0,
        help="how often all are read; 0: as often as it helps",
    )
    r.add_argument("--rate", type=float, default=2e-4, help="how fast it learns")
    r.add_argument("--rank", type=int, default=16, help="how much it can learn")
    r.add_argument(
        "--length", type=int, default=2048, help="longest example, in tokens"
    )
    r.add_argument("--batch", type=int, default=0, help="examples at once")
    r.add_argument("--on-processor", action="store_true")
    r.add_argument("--download-only", action="store_true")
    a = commands.add_parser("ask", help="ask a complete training questions")
    a.add_argument("name", help="a complete training")
    a.add_argument("questions", help='a file with {"id": "question", ...}')
    f = commands.add_parser("folder", help="for NVIDIA Dynamo, vLLM and SGLang")
    f.add_argument("name", help="a complete training")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            show()
        elif args.command == "check":
            check(args.examples)
        else:
            for number in ("epochs", "rate", "rank", "length", "batch"):
                least = 0 if number in ("batch", "epochs") else 1e-9  # 0: automatic
                if getattr(args, number, 1) < least:
                    raise Refused(f"--{number} must be more than 0.")
            with alone():
                if args.command == "run":
                    run(args)
                elif args.command == "ask":
                    ask(args.name, args.questions)
                elif args.command == "folder":
                    make_folder(args.name)
                else:
                    {"install": install, "remove": remove}[args.command]()
    except Refused as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
