"""Training a model on this computer (#945): scripts/train.py.

Docker and nvidia-smi are stand-ins that write down what they were asked, and
the downloads come from a folder. What the tools themselves do can't be tested
here: that was tried with the real images, and docs/user/train-a-model.md says
with which result.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import platform
import re
import tarfile

import pytest
import yaml

from conftest import REPO

spec = importlib.util.spec_from_file_location("train", REPO / "scripts" / "train.py")
train = importlib.util.module_from_spec(spec)
spec.loader.exec_module(train)

CARD = "NVIDIA RTX 5090, 32768, 30000, 590.12"
DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >> "$LOG"
case "$1" in
    image)
        case "$2" in
            inspect) grep -qxF "$3" "$IMAGES" ;;
            rm) sed -i "\|$3|d" "$IMAGES" ;;
        esac ;;
    pull) echo "$2" >> "$IMAGES" ;;
    info) echo "$PLACE" ;;
    run)
        out="$(printf '%s\n' "$@" | sed -n 's|^--volume=\(.*\):/out$|\1|p')"
        case "$*" in
            *finish.py*) [ -e "$PLACE/finish-fails" ] && exit 3
                touch "$out/${!#}.gguf" ;;
            *entrypoint=chown*) ;;
            *) echo "learning"; mkdir -p "$out/checkpoints/checkpoint-50"
                [ -e "$PLACE/training-fails" ] && exit 7 ;;
        esac
        exit 0 ;;
esac
"""


def example(question="What is a NODE?", answer="A computer that runs a model."):
    return json.dumps(
        {
            "messages": [
                {"role": "user", "content": question},
                {"role": "assistant", "content": answer},
            ]
        }
    )


class Computer:
    def __init__(self, place, monkeypatch, capsys):
        self.place, self.capsys = place, capsys
        self.home = place / "training"
        programs = place / "bin"
        programs.mkdir()
        self.program(programs / "docker", DOCKER)
        self.smi = programs / "nvidia-smi"
        self.cards(CARD)
        self.images, self.log = place / "images", place / "log"
        self.images.touch(), self.log.touch()
        monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
        monkeypatch.setenv("LOG", str(self.log))
        monkeypatch.setenv("IMAGES", str(self.images))
        monkeypatch.setenv("PLACE", str(place))
        monkeypatch.setenv("NETTRADES_TRAINING_DIR", str(self.home))
        monkeypatch.setattr(platform, "machine", lambda: "x86_64")
        monkeypatch.setattr(train, "memory_gb", lambda: 16.0)
        # What is downloaded: a small model, and llama.cpp.
        self.site = place / "site"
        self.site.mkdir()
        found = json.loads((REPO / "deploy/training/catalogue.json").read_text())
        engine = found["llama.cpp"]
        for what in (engine["source"], engine["programs"]["x86_64"]):
            what["url"], what["sha256"] = self.archive(f"{len(self.files())}.tar.gz")
        model = found["models"][0]
        model["url"] = f"file://{self.site}/"
        for f in model["files"]:
            self.site.joinpath(f["file"]).write_text(f["file"])
            f["bytes"] = len(f["file"])
            f["sha256"] = hashlib.sha256(f["file"].encode()).hexdigest()
        self.model, self.found = model["id"], found
        monkeypatch.setattr(train, "catalogue", lambda: found)
        self.examples = place / "examples.jsonl"
        self.write(*(example(f"Question {n}?") for n in range(12)))

    @staticmethod
    def program(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def cards(self, *lines):
        text = "\n".join(lines)
        self.program(self.smi, f"#!/bin/bash\ncat <<'X'\n{text}\nX\n")

    def files(self):
        return list(self.site.iterdir())

    def archive(self, name):
        path = self.site / name
        with tarfile.open(path, "w:gz") as tar:
            entry = tarfile.TarInfo("top/file")
            tar.addfile(entry, io.BytesIO(b""))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return f"file://{path}", digest

    def write(self, *lines):
        self.examples.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def __call__(self, *args):
        """The exit code, and everything that was said."""
        code = train.main([str(a) for a in args])
        said = self.capsys.readouterr()
        return code, said.out + said.err

    def train(self, *more, name="mine"):
        return self("run", name, self.examples, "--model", self.model, *more)

    def asked(self, word):
        return [x for x in self.log.read_text().splitlines() if x.startswith(word)]


@pytest.fixture
def computer(tmp_path, monkeypatch, capsys):
    return Computer(tmp_path, monkeypatch, capsys)


# ── What is in the catalogue ────────────────────────────────────────────────
def test_everything_has_a_digest():
    found = train.catalogue()
    for tool in found["tools"]:
        assert re.fullmatch(r"[a-z/]+@sha256:[0-9a-f]{64}", tool["image"])
    for model in found["models"]:
        # A commit, and not a branch whose files can change.
        assert re.search(r"/resolve/[0-9a-f]{40}/$", model["url"])
        for f in model["files"]:
            assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"]), f
            assert re.fullmatch(r"[\w.-]+", f["file"])


def test_llama_cpp_is_the_one_that_the_cluster_runs():
    engine = train.catalogue()["llama.cpp"]
    text = (REPO / "deploy/docker/Dockerfile.cluster-engine").read_text()
    for what in engine["programs"].values():
        assert what["url"] in text and what["sha256"] in text


# ── Examples ────────────────────────────────────────────────────────────────
def test_examples_are_read(computer):
    lines = [example(f"Question {n}?") for n in range(11)]
    private = example("Write to ada@example.com")
    computer.write(*lines, lines[0], "", private)
    code, said = computer("check", computer.examples)
    assert code == 0
    assert "11 examples can be used" in said and "1 are there twice" in said
    assert "1 are left out" in said and "line 14" in said
    assert "ada@" not in said  # only where it is


@pytest.mark.parametrize(
    "line",
    [
        "no JSON",
        "[]",
        '{"messages": []}',
        '{"messages": [{"role": "user", "content": "x"}]}',
        '{"messages": [{"role": "assistant", "content": "x"}]}',
        '{"messages": [{"role": "tool", "content": "x"}]}',
        example(answer=" "),
        example(answer="x").replace('"x"', "null"),
    ],
)
def test_a_line_that_is_no_example_is_named(computer, line):
    computer.write(example(), line)
    code, said = computer("check", computer.examples)
    assert code == 1 and "Line 2 of" in said


def test_too_few_examples(computer):
    computer.write(example())
    code, said = computer("check", computer.examples)
    assert code == 1 and "At least 10" in said


# ── Installing ──────────────────────────────────────────────────────────────
def test_a_tool_is_installed_and_removed(computer):
    assert computer("install", "unsloth")[0] == 0
    assert "installed already" in computer("install", "unsloth")[1]
    (pulled,) = computer.asked("pull")
    assert "@sha256:" in pulled
    assert "Unsloth, for one graphics card: installed" in computer("list")[1]
    assert computer("remove", "unsloth")[0] == 0
    assert computer.images.read_text() == ""
    assert "isn't installed" in computer("remove", "unsloth")[1]


def test_what_is_refused_before_anything_is_downloaded(computer, monkeypatch):
    code, said = computer("install", "other")
    assert code == 1 and "There are: unsloth, axolotl" in said
    code, said = computer.train()
    assert code == 1 and "nettrades train install unsloth" in said
    full = type("Usage", (), {"free": 5 * train.GB})
    monkeypatch.setattr(train.shutil, "disk_usage", lambda place: full)
    code, said = computer("install", "unsloth")
    assert code == 1 and "disk space; 5 GB are free" in said
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    assert computer("install", "axolotl")[0] == 1
    assert computer.asked("pull") == [] and computer.asked("run") == []


# ── Is the computer good enough? ────────────────────────────────────────────
def test_the_card_has_to_be_there_and_free(computer):
    computer("install", "unsloth"), computer("install", "axolotl")
    computer.cards("NVIDIA RTX 5090, 32768, 300, 590.12")
    code, said = computer.train()
    assert code == 1 and "something uses it" in said and "0.3 GB are free" in said
    computer.cards("NVIDIA GT 1030, 1024, 1000, 590.12")
    code, said = computer.train()
    assert code == 1 and "something uses it" not in said
    computer.cards("NVIDIA RTX 5090, 32768, 30000, 575.1")
    code, said = computer.train("--tool", "axolotl")
    assert code == 1 and "driver 580 or newer" in said
    computer.cards()
    code, said = computer.train()
    assert code == 1 and "--on-processor" in said
    assert computer.asked("run") == []


def test_enough_memory_on_the_processor(computer, monkeypatch):
    computer("install", "unsloth")
    monkeypatch.setattr(train, "memory_gb", lambda: 1.0)
    code, said = computer.train("--on-processor")
    assert code == 1 and "of memory; 1 GB are free" in said


# ── Training ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("tool", ["unsloth", "axolotl"])
def test_a_model_is_trained(computer, tool):
    computer("install", tool)
    code, said = computer.train("--tool", tool)
    assert code == 0, said
    home = computer.home / "mine"
    assert f"Complete: {home}/out/mine.gguf" in said
    assert (home / "log.txt").read_text() == "learning\n"
    runs = computer.asked("run")
    for asked in runs:
        # Nothing gets out, and nothing but the folder of the training is written.
        assert "--network=none" in asked and "--cap-drop=ALL" in asked
        assert "--read-only" in asked and "no-new-privileges" in asked
        volumes = re.findall(r"--volume=(\S+)", asked)
        assert [v for v in volumes if not v.endswith(":ro")] == [f"{home}/out:/out"]
    learns, *_, makes = [r for r in runs if "entrypoint=chown" not in r]
    assert "--gpus=all" in learns and "--gpus" not in makes
    assert computer.home.stat().st_mode & 0o777 == 0o700
    # Once more: nothing is left to do.
    before = len(runs)
    assert "complete already" in computer.train("--tool", tool)[1]
    assert len(computer.asked("run")) == before


def test_what_axolotl_wrote_as_root_is_given_back(computer, monkeypatch):
    monkeypatch.setattr(os, "getuid", lambda: 1234)
    computer("install", "axolotl")
    assert computer.train("--tool", "axolotl")[0] == 0
    back = [r for r in computer.asked("run") if "entrypoint=chown" in r]
    assert len(back) == 2 and all("1234:" in r for r in back)


def test_axolotl_can_read_what_was_given_back(computer):
    """Root without any rights can't read a file of somebody else that only they
    may read. Axolotl's adapter is such a file once it was given back, and the
    last step has to read it. So does a training that goes on."""
    for tool, rights in (("axolotl", ["DAC_OVERRIDE"]), ("unsloth", [])):
        computer("install", tool)
        computer.log.write_text("")
        assert computer.train("--tool", tool, name=tool)[0] == 0
        steps = [r for r in computer.asked("run") if "entrypoint=chown" not in r]
        assert len(steps) == 2
        for asked in steps:
            assert re.findall(r"--cap-add=(\S+)", asked) == rights


def test_it_is_given_back_too_when_somebody_stops_the_training(computer, monkeypatch):
    class Stopped:
        def read1(self, _size):
            raise KeyboardInterrupt

    start = train.subprocess.Popen

    def popen(command, *args, **more):
        running = start(command, *args, **more)
        if "--entrypoint=axolotl" in command:
            running.communicate()
            running.stdout = Stopped()
        return running

    monkeypatch.setattr(os, "getuid", lambda: 1234)
    computer("install", "axolotl")
    monkeypatch.setattr(train.subprocess, "Popen", popen)
    code, said = computer.train("--tool", "axolotl")
    assert code == 1 and "goes on from the last checkpoint" in said
    # First the container has to have ended.
    assert [x.split()[0] for x in computer.log.read_text().splitlines()][-2:] == [
        "stop",
        "run",
    ]
    assert "--entrypoint=chown" in computer.asked("run")[-1]


def test_it_goes_on_where_it_stopped(computer):
    computer("install", "unsloth")
    (computer.place / "training-fails").touch()
    code, said = computer.train()
    assert code == 1 and "error (7)" in said and "log.txt" in said
    settings = computer.home / "mine" / "settings.json"
    assert json.loads(settings.read_text())["resume"] is False
    (computer.place / "training-fails").unlink()
    (computer.place / "finish-fails").touch()
    assert computer.train()[0] == 1
    assert json.loads(settings.read_text())["resume"] is True
    (computer.place / "finish-fails").unlink()
    computer.log.write_text("")
    assert computer.train()[0] == 0
    # Only the last step was left.
    (asked,) = computer.asked("run")
    assert "finish.py" in asked


def test_another_training_needs_another_name(computer):
    computer("install", "unsloth")
    assert computer.train()[0] == 0
    code, said = computer.train("--epochs", "5")
    assert code == 1 and "other settings (epochs)" in said
    computer.write(*(example(f"Other {n}?") for n in range(12)))
    assert "other settings (examples)" in computer.train()[1]
    assert computer.train(name="second")[0] == 0


@pytest.mark.parametrize("name", ["models", "../x", "A b", "-x", ""])
def test_a_name_is_no_path(computer, name):
    code, said = computer("run", "--", name, computer.examples)
    assert code == 1 and "small letters" in said


def test_one_at_a_time(computer):
    with train.alone():
        code, said = computer.train()
    assert code == 1 and "running already" in said


# ── Downloads ───────────────────────────────────────────────────────────────
def test_a_file_that_isnt_the_right_one_isnt_used(computer):
    computer("install", "unsloth")
    (computer.site / "config.json").write_text("something else")
    code, said = computer.train("--download-only")
    assert code == 1 and "checksum" in said
    model = computer.home / "models" / computer.model
    assert not (model / "config.json").exists()
    assert not list(model.glob("*.part"))
    (computer.site / "config.json").write_text("config.json")
    code, said = computer.train("--download-only")
    assert code == 0 and (model / "config.json").exists()
    assert computer.asked("run") == []


def test_a_model_of_ones_own(computer):
    computer("install", "unsloth")
    own = computer.place / "own"
    own.mkdir()
    code, said = computer("run", "mine", computer.examples, "--model", own)
    assert code == 1 and "holds no model" in said
    (own / "config.json").touch(), (own / "model.safetensors").touch()
    assert computer("run", "mine", computer.examples, "--model", own)[0] == 0
    assert f"--volume={own}:/base:ro" in computer.asked("run")[0]


# ── What Axolotl is told ────────────────────────────────────────────────────
@pytest.mark.parametrize("cards", [0, 1, 2])
def test_the_settings_of_axolotl_fit_the_computer(cards):
    settings = {
        "rank": 8,
        "length": 512,
        "batch": 2,
        "accumulate": 4,
        "epochs": 3,
        "steps": 0,
        "rate": 0.0002,
        "seed": 1,
        "save_every": 50,
        "resume": True,
    }
    text = train.axolotl_settings(settings, cards)
    assert "$" not in text and "\n# end" not in text
    told = yaml.safe_load(text)
    assert told["adapter"] == ("qlora" if cards else "lora")
    assert told.get("load_in_4bit", False) is (cards > 0)
    assert ("fsdp_config" in told) is (cards > 1)
    assert told.get("float32", False) is (cards == 0)
    assert told["lora_alpha"] == 16 and told["max_steps"] is None
    assert told["datasets"][0]["roles_to_train"] == ["assistant"]
    assert told["use_wandb"] is False and told["use_mlflow"] is False
