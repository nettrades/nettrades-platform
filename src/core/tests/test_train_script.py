"""Training a model on this computer (#945): scripts/train.py.

Docker and nvidia-smi are stand-ins that write down what they were asked, and
the downloads come from a folder. What the libraries do can't be tested here: that
was tried with the real image, and docs/user/train-a-model.md says with which
result.
"""

from __future__ import annotations

import email.message
import hashlib
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import tarfile
from importlib.metadata import PackagePath

import pytest

from conftest import REPO

TRAINING = REPO / "deploy" / "training"


def program(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


train = program(REPO / "scripts" / "train.py")
licences = program(TRAINING / "licences.py")

CARD = "GPU-1, NVIDIA RTX 5090, 32768, 30000, 590.12"
DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >> "$LOG"
case "$1" in
    image)
        case "$2" in
            inspect) grep -qxF "$3" "$IMAGES" ;;
            ls) cat "$IMAGES" ;;
            rm) shift 2; for i in "$@"; do sed -i "\|$i|d" "$IMAGES"; done ;;
        esac ;;
    build) [ -e "$PLACE/build-fails" ] && exit 1
        echo "${2#--tag=}" >> "$IMAGES" ;;
    info) echo "$PLACE" ;;
    run)
        out="$(printf '%s\n' "$@" | sed -n 's|^--volume=\(.*\):/out$|\1|p')"
        case "$*" in
            *finish.py*) [ -e "$PLACE/finish-fails" ] && exit 3
                case "${!#}" in
                    folder) mkdir "$out/${@: -2:1}" ;;
                    *) touch "$out/${!#}.gguf" ;;
                esac ;;
            *ask.py*) [ -e "$PLACE/ask-fails" ] && exit 1
                echo '{"a": "Yes."}' > "$out/answers.json" ;;
            *) echo "learning"; mkdir -p "$out/checkpoints/checkpoint-50"
                [ -e "$PLACE/training-fails" ] && exit 7
                now="$(dirname "$out")/now.json"; cat "$now" >> "$PLACE/nows"
                fits="$(cat "$PLACE/fits" 2>/dev/null || echo 8)"
                [ "$(grep -oP '"batch": \K\d+' "$now")" -gt "$fits" ] && exit 42
                true ;;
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
    assert re.search(
        r"^FROM python:\S+@sha256:[0-9a-f]{64}$",
        (TRAINING / "Dockerfile").read_text(),
        re.M,
    )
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
def test_it_is_installed_and_removed(computer):
    assert computer("install")[0] == 0
    assert "installed already" in computer("install")[1]
    (built,) = computer.asked("build ")
    assert built.endswith(str(TRAINING)) and train.image() in built
    assert "What trains models: installed" in computer("list")[1]
    assert computer("remove")[0] == 0
    assert computer.images.read_text() == ""
    # Docker keeps the steps of a build. Ours go too, both times, and no others.
    (mark,) = set(computer.asked("builder"))
    assert (
        mark == "builder prune --all --force --filter description~=nettrades-training"
    )
    assert len(computer.asked("builder")) == 2
    assert "isn't installed" in computer("remove")[1]


def test_an_update_builds_a_new_one(computer, monkeypatch, tmp_path):
    computer("install")
    before = train.image()
    changed = tmp_path / "programs"
    shutil.copytree(TRAINING, changed)
    with open(changed / "requirements.txt", "a") as f:
        f.write("# another version\n")
    monkeypatch.setattr(train, "PROGRAMS", changed)
    code, said = computer.train()
    assert code == 1 and "an update has changed it" in said
    # One that can't be built takes nothing away.
    (computer.place / "build-fails").touch()
    assert computer("install")[0] == 1
    assert computer.images.read_text().split() == [before]
    (computer.place / "build-fails").unlink()
    assert computer("install")[0] == 0
    assert computer.images.read_text().split() == [train.image()] != [before]


def test_what_is_refused_before_anything_is_downloaded(computer, monkeypatch):
    code, said = computer.train()
    assert code == 1 and "nettrades train install" in said
    full = type("Usage", (), {"free": 5 * train.GB})
    monkeypatch.setattr(train.shutil, "disk_usage", lambda place: full)
    code, said = computer("install")
    assert code == 1 and "disk space; 5 GB are free" in said
    monkeypatch.setattr(platform, "machine", lambda: "riscv64")
    code, said = computer("install")
    assert code == 1 and "x86_64 or aarch64" in said
    assert computer.train("--on-processor")[0] == 1
    assert computer.asked("build ") == [] and computer.asked("run") == []


# ── Licences ────────────────────────────────────────────────────────────────
class Package:
    """What licences.py reads of a package that is installed."""

    def __init__(self, folder, name="some", files=(), **about):
        self.metadata = email.message.Message()
        self.metadata["Name"] = name
        for key, value in about.items():
            self.metadata[key.replace("_", "-")] = value
        self.files = []
        for n, text in enumerate(files):
            path = PackagePath(f"{name}{n}.py")
            (folder / path).write_text(text)
            path.dist = self
            self.files.append(path)
        self.locate_file = lambda path: folder / path


MIT = "# SPDX-License-Identifier: MIT\n"


@pytest.mark.parametrize(
    "about",
    [
        {"License_Expression": "MIT"},
        {"License_Expression": "MPL-2.0 AND (MIT OR Apache-2.0 WITH LLVM-exception)"},
        {"License": "Apache 2.0 License"},
        {"License": "x" * 900, "Classifier": "License :: OSI Approved :: MIT License"},
        {"name": "nvidia-cublas", "License": "NVIDIA Proprietary Software"},
    ],
)
def test_a_licence_that_was_looked_at(tmp_path, about):
    assert list(licences.problems([Package(tmp_path, files=[MIT, ""], **about)])) == []


@pytest.mark.parametrize(
    "about, named",
    [
        ({"License_Expression": "AGPL-3.0-only"}, "AGPL-3.0-only"),
        ({"License_Expression": "Apache-2.0 AND AGPL-3.0-only"}, "AGPL-3.0-only"),
        ({"License_Expression": "LicenseRef-Community"}, "LicenseRef-Community"),
        ({"License": "GPLv3"}, "GPLv3"),
        ({}, "doesn't say"),
    ],
)
def test_any_other_licence_stops_the_build(tmp_path, about, named):
    (found,) = licences.problems([Package(tmp_path, **about)])
    assert found.startswith("some: ") and named in found


def test_a_file_can_say_something_else_than_its_package(tmp_path):
    other = '"""Text."""\n# SPDX-License-Identifier: AGPL-3.0-only\nimport os\n'
    package = Package(tmp_path, files=[MIT, other], License_Expression="Apache-2.0")
    (found,) = licences.problems([package])
    assert "AGPL-3.0-only" in found and "some1.py" in found


def test_a_file_that_was_looked_at_counts_for_itself_only(tmp_path, monkeypatch):
    odd = "# SPDX-License-Identifier: LicenseRef-Odd\n"
    package = Package(tmp_path, files=[odd, odd], License_Expression="Apache-2.0")
    monkeypatch.setattr(licences, "LOOKED_AT_FILES", {"some0.py": "Apache-2.0"})
    (found,) = licences.problems([package])
    assert found == "some: LicenseRef-Odd, in some1.py"


def test_the_image_is_built_only_with_licences_that_were_looked_at():
    text = (TRAINING / "Dockerfile").read_text()
    assert "--require-hashes --only-binary=:all:" in text
    assert text.index("pip install") < text.index("RUN python /nettrades-training/lic")
    # scripts/train.py finds the steps by this name when it empties the build cache.
    steps = re.findall(r"^(?:COPY|RUN) .*", text, re.M)
    assert len(steps) == 5 and all("nettrades-training" in s for s in steps)
    # Without it llama-quantize doesn't start, and no model file is made.
    assert "--no-install-recommends libgomp1" in text


# ── Is the computer good enough? ────────────────────────────────────────────
def test_the_card_has_to_be_there_and_free(computer):
    computer("install")
    computer.cards("GPU-1, NVIDIA RTX 5090, 32768, 300, 590.12")
    code, said = computer.train()
    assert code == 1 and "something uses it" in said and "0.3 GB are free" in said
    computer.cards("GPU-1, NVIDIA GT 1030, 1024, 1000, 590.12")
    code, said = computer.train()
    assert code == 1 and "something uses it" not in said
    computer.cards("GPU-1, NVIDIA RTX 5090, 32768, 30000, 575.1")
    code, said = computer.train()
    assert code == 1 and "driver 580 or newer" in said
    computer.cards()
    code, said = computer.train()
    assert code == 1 and "--on-processor" in said
    assert computer.asked("run") == []


def test_enough_memory_on_the_processor(computer, monkeypatch):
    computer("install")
    monkeypatch.setattr(train, "memory_gb", lambda: 1.0)
    code, said = computer.train("--on-processor")
    assert code == 1 and "of memory; 1 GB are free" in said


def card(number, free):
    return f"GPU-{number}, NVIDIA RTX 5090, 32768, {int(free * 1024)}, 590.12"


def test_the_cards_that_are_used(computer):
    computer("install")
    need = computer.found["models"][0]["card_gb"] = 10

    def used(name):
        code, said = computer.train(name=name)
        if code:
            return said
        learns = computer.asked("run")[-2]
        return re.search(r'--gpus="device=(\S+)"', learns)[1]

    # The one with the most room, when the model fits on it.
    computer.cards(card(1, need), card(2, need + 1))
    assert used("one") == "GPU-2"
    # All of them, when it is too big for each.
    computer.cards(card(1, 6), card(2, 6))
    assert used("both") == "GPU-1,GPU-2"
    computer.cards(card(1, 5), card(2, 5))
    assert "9.0 GB are free" in used("neither")


# ── Training ────────────────────────────────────────────────────────────────
def test_a_model_is_trained(computer):
    computer("install")
    code, said = computer.train()
    assert code == 0, said
    home = computer.home / "mine"
    assert f"Complete: {home}/out/mine.gguf" in said
    assert (home / "log.txt").read_text() == "learning\n"
    runs = computer.asked("run")
    for asked in runs:
        # Nothing gets out, and nothing but the folder of the training is written.
        assert "--network=none" in asked and "--cap-drop=ALL" in asked
        assert "--read-only" in asked and "no-new-privileges" in asked
        # Nothing is looked for on the internet, code for a graphics card neither.
        assert "HF_HUB_OFFLINE=1" in asked and "USE_HUB_KERNELS=NO" in asked
        volumes = re.findall(r"--volume=(\S+)", asked)
        assert [v for v in volumes if not v.endswith(":ro")] == [f"{home}/out:/out"]
        # With the rights of the person who started it, and no more.
        assert f"--user={os.getuid()}:{os.getgid()}" in asked
        assert "--cap-add" not in asked and train.image() in asked
    learns, makes = runs
    assert "train_adapter.py" in learns and "finish.py" in makes
    assert '--gpus="device=GPU-1"' in learns and "--gpus" not in makes
    assert computer.home.stat().st_mode & 0o777 == 0o700
    assert not (home / "examples").exists()  # people wrote them; it was a copy
    # Once more: nothing is left to do.
    before = len(runs)
    assert "complete already" in computer.train()[1]
    assert len(computer.asked("run")) == before


def test_somebody_stops_the_training(computer, monkeypatch):
    class Stopped:
        def read1(self, _size):
            raise KeyboardInterrupt

    start = train.subprocess.Popen

    def popen(command, *args, **more):
        running = start(command, *args, **more)
        if "/program/train_adapter.py" in command:
            running.communicate()
            running.stdout = Stopped()
        return running

    computer("install")
    monkeypatch.setattr(train.subprocess, "Popen", popen)
    code, said = computer.train()
    assert code == 1 and "goes on from the last checkpoint" in said
    assert computer.log.read_text().splitlines()[-1] == "stop nettrades-train-mine"


def test_it_goes_on_where_it_stopped(computer):
    computer("install")
    (computer.place / "training-fails").touch()
    code, said = computer.train()
    assert code == 1 and "error (7)" in said and "log.txt" in said
    settings = computer.home / "mine" / "now.json"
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
    computer("install")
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
    computer("install")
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


def tried(computer):
    """How each try began: examples at once, how many such groups in a step, whether
    it goes on from a checkpoint, and whether the model is in 4 bits."""
    decoder, text, found = json.JSONDecoder(), (computer.place / "nows").read_text(), []
    while text := text.lstrip():
        now, end = decoder.raw_decode(text)
        keys = ("batch", "accumulate", "resume", "four_bits")
        found.append(tuple(now[k] for k in keys))
        text = text[end:]
    return found


def test_as_many_at_once_as_the_card_has_room_for(computer):
    computer("install")
    (computer.place / "fits").write_text("2")
    code, said = computer.train()
    assert code == 0 and "goes on with 2" in said
    # Each step learns from 8 all the time, so the checkpoint counts.
    assert tried(computer) == [
        (8, 1, False, False),
        (4, 2, True, False),
        (2, 4, True, False),
    ]


def test_not_even_one_has_room(computer):
    computer("install")
    (computer.place / "fits").write_text("0")
    code, said = computer.train()
    assert code == 1 and "Take a smaller model or a smaller --length" in said
    # First in full with fewer and fewer, then the same with 4 bits.
    assert [(b, bits) for b, _, _, bits in tried(computer)] == [
        (b, bits) for bits in (False, True) for b in (8, 4, 2, 1)
    ]


def test_a_model_that_is_too_large_in_full(computer):
    """It is learned in 4 bits from the beginning: trying the other takes time."""
    computer("install")
    model = computer.home / "models" / computer.model
    computer.train("--download-only")
    computer.cards("GPU-1, NVIDIA RTX 5090, 32768, 2900, 590.12")
    assert model.exists()
    assert computer.train()[0] == 0
    assert tried(computer) == [(8, 1, False, True)]


def test_a_processor_needs_no_4_bits(computer):
    computer("install")
    assert computer.train("--on-processor")[0] == 0
    assert [bits for *_, bits in tried(computer)] == [False]


def test_who_says_a_number_gets_it(computer):
    computer("install")
    (computer.place / "fits").write_text("2")
    assert computer.train("--batch", "4")[0] == 1
    assert tried(computer) == [(4, 2, False, False), (4, 2, True, True)]


@pytest.mark.parametrize(
    "examples, epochs, held_out",
    [
        (10, 40, 0),
        (13, 31, 0),
        (40, 10, 0),
        (50, 10, 5),
        (300, 10, 30),
        (5000, 10, 100),
    ],
)
def test_how_often_and_what_stays_aside(examples, epochs, held_out):
    assert train.epochs_for(examples) == epochs
    assert train.held_out(examples) == held_out


def test_automatic_until_somebody_says_a_number(computer):
    computer("install")
    computer.write(*(example(f"Question {n}?") for n in range(60)))
    settings = computer.home / "mine" / "settings.json"
    computer.train()
    noted = json.loads(settings.read_text())
    assert (noted["epochs"], noted["held_out"]) == (10, 6)
    computer.train("--epochs", "5", name="other")
    noted = json.loads((computer.home / "other" / "settings.json").read_text())
    assert (noted["epochs"], noted["held_out"]) == (5, 0)


def test_a_complete_training_for_a_data_centre(computer):
    """The folder that Dynamo, vLLM and SGLang load, without training again."""
    code, said = computer("folder", "mine")
    assert code == 1 and "no complete training 'mine'" in said
    computer("install")
    computer.train()
    code, said = computer("folder", "mine")
    assert code == 0 and f"Complete: {computer.home}/mine/out/mine" in said
    *_, asked = runs = computer.asked("run")
    assert asked.endswith("finish.py mine folder") and "--network=none" in asked
    assert f"--volume={computer.home}/models/{computer.model}:/base:ro" in asked
    assert computer("folder", "mine")[0] == 0  # once more: it is there
    assert computer.asked("run") == runs


def test_the_model_for_the_folder_is_gone(computer):
    computer("install")
    computer.train()
    shutil.rmtree(computer.home / "models" / computer.model)
    code, said = computer("folder", "mine")
    assert code == 1 and "isn't in" in said
    assert computer("folder", "../mine")[0] == 1


def test_it_is_asked_questions(computer):
    """The result, as a file, on the processor and without a network."""
    questions = computer.place / "questions.json"
    code, said = computer("ask", "mine", questions)
    assert code == 1 and "no complete training 'mine'" in said
    computer("install")
    computer.train()
    code, said = computer("ask", "mine", questions)
    assert code == 1 and "can't be read" in said
    questions.write_text('{"a": "May we?"}')
    answers = computer.home / "mine" / "out" / "answers.json"
    for _ in range(2):  # the second time these are new answers, not the old ones
        code, said = computer("ask", "mine", questions)
        assert code == 0 and f"Complete: {answers}" in said
    asked = computer.asked("run")[-1]
    assert "--network=none" in asked and "--gpus" not in asked
    assert f"--volume={computer.home}/mine/out/mine.gguf:/model.gguf:ro" in asked
    assert f"--volume={questions}:/questions.json:ro" in asked
    (computer.place / "ask-fails").touch()
    code, said = computer("ask", "mine", questions)
    assert code == 1 and "gave no answers" in said and not answers.exists()
    assert computer("ask", "../mine", questions)[0] == 1


def test_a_model_of_ones_own(computer):
    computer("install")
    own = computer.place / "own"
    own.mkdir()
    code, said = computer("run", "mine", computer.examples, "--model", own)
    assert code == 1 and "holds no model" in said
    (own / "config.json").touch(), (own / "model.safetensors").touch()
    assert computer("run", "mine", computer.examples, "--model", own)[0] == 0
    assert f"--volume={own}:/base:ro" in computer.asked("run")[0]


def test_the_everyday_questions_arent_those_of_the_test():
    """Whether a model forgot something can't be measured with what it learned."""
    everyday = program(TRAINING / "everyday.py").QUESTIONS
    general = program(REPO / "scripts" / "testing" / "training_use_cases.py").GENERAL
    assert len(set(everyday)) == len(everyday) >= 100
    plain = {q.casefold().strip(" ?.!") for q in everyday}
    assert not plain & {q.casefold().strip(" ?.!") for q, *_ in general}
